#!/usr/bin/env bash
# Upload the widget, the admin panel and (optionally) the demo website to the
# stack's S3 site bucket, pointed at the stack's API, then refresh CloudFront.
#
#   scripts/deploy_site.sh --stack neubie-prod [--region us-east-1] [--with-demo-site] [--dry-run]
#
# Needs the AWS CLI v2 signed in to the account that holds the stack.
# Hosted layout (mirrors the repository, so the demo pages' relative links work):
#   /widget/neu-widget.js, /widget/neu-widget.css, /widget/assets/...
#   /admin/index.html (admin_panel_navy.html, open it by that full path) + /admin/admin-config.js
#   /front-end/...                      only with --with-demo-site
#   /index.html, /404.html
set -euo pipefail

STACK=""
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
WITH_DEMO=0
DRY_RUN=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --stack) STACK="$2"; shift 2 ;;
    --region) REGION="$2"; shift 2 ;;
    --with-demo-site) WITH_DEMO=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) sed -n 2,12p "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$STACK" ]] || { echo "Usage: $0 --stack <stack-name> [--region <region>] [--with-demo-site] [--dry-run]" >&2; exit 2; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEV_API="https://amccp1clpb.execute-api.us-east-1.amazonaws.com"

output() {
  aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}

API_URL="$(output ApiUrl)"
BUCKET="$(output SiteBucketName)"
DIST_ID="$(output SiteDistributionId)"
SITE_URL="$(output SiteUrl)"
for v in API_URL BUCKET DIST_ID SITE_URL; do
  [[ -n "${!v}" && "${!v}" != "None" ]] || { echo "Stack output for $v not found. Is '$STACK' deployed in $REGION?" >&2; exit 1; }
done

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

# --- widget -------------------------------------------------------------------
mkdir -p "$STAGE/widget/assets"
cp "$ROOT/widget/neu-widget.css" "$STAGE/widget/"
cp "$ROOT/widget/assets/"*.png "$STAGE/widget/assets/"
# Point the widget's default apiBase at this stack. Pages can still override it
# with window.NeuWidgetConfig = { apiBase: ... }.
sed "s#${DEV_API}#${API_URL}#g" "$ROOT/widget/neu-widget.js" > "$STAGE/widget/neu-widget.js"
grep -q "$API_URL" "$STAGE/widget/neu-widget.js" || { echo "Could not set apiBase in neu-widget.js" >&2; exit 1; }

# --- admin panel ----------------------------------------------------------------
mkdir -p "$STAGE/admin"
cp "$ROOT/admin_panel_navy.html" "$STAGE/admin/index.html"
printf "window.NeubieAdminConfig = { apiBase: '%s' };\n" "$API_URL" > "$STAGE/admin/admin-config.js"

# --- demo site (optional) -----------------------------------------------------
if [[ $WITH_DEMO -eq 1 ]]; then
  # Same allow-list as widget/serve_demo.py: only public web assets.
  (cd "$ROOT" && find front-end -type f \( -iname '*.htm' -o -iname '*.html' -o -iname '*.css' -o -iname '*.js' \
      -o -iname '*.webp' -o -iname '*.jpg' -o -iname '*.png' -o -iname '*.svg' -o -iname '*.ico' \
      -o -iname '*.woff' -o -iname '*.woff2' -o -iname '*.ttf' -o -iname '*.otf' -o -iname '*.mp4' \
      -o -path 'front-end/css2*' -o -path 'front-end/css/avenir' \) -print0 \
    | while IFS= read -r -d '' f; do mkdir -p "$STAGE/$(dirname "$f")"; cp "$f" "$STAGE/$f"; done)
  HOME_LINK='<p><a href="/front-end/main/index.htm">Demo website with Neubie</a></p>'
else
  HOME_LINK=''
fi

cat > "$STAGE/index.html" <<HTML
<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Neubie</title><link rel="stylesheet" href="/widget/neu-widget.css"></head>
<body style="font-family:system-ui,sans-serif;max-width:40rem;margin:3rem auto;padding:0 1rem;line-height:1.5">
<h1>Neubie, the Ask NEU assistant</h1>
<p>Open the chat with the button in the corner.</p>
${HOME_LINK}
<p><a href="/admin/index.html">Admin panel</a> (staff only)</p>
<script src="/widget/neu-widget.js" defer></script>
</body></html>
HTML
cat > "$STAGE/404.html" <<'HTML'
<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Not found</title></head>
<body style="font-family:system-ui,sans-serif;margin:3rem"><h1>Page not found</h1><p><a href="/">Back to Neubie</a></p></body></html>
HTML

echo "API:     $API_URL"
echo "Bucket:  s3://$BUCKET"
echo "Site:    $SITE_URL"
if [[ $DRY_RUN -eq 1 ]]; then
  (cd "$STAGE" && find . -type f | sort | head -50)
  echo "(dry run: nothing uploaded)"
  exit 0
fi

# HTML and config change with every deploy; other files are cached for 5 minutes
# (their names are not content-hashed).
aws s3 sync "$STAGE" "s3://$BUCKET" --region "$REGION" --delete \
  --exclude '*.html' --exclude '*.htm' --exclude 'admin/admin-config.js' \
  --cache-control 'public, max-age=300'
aws s3 sync "$STAGE" "s3://$BUCKET" --region "$REGION" \
  --exclude '*' --include '*.html' --include '*.htm' --include 'admin/admin-config.js' \
  --cache-control 'no-cache'
# The saved Google Fonts / Avenir stylesheets have no file extension, so S3
# would serve them as binary and browsers would refuse them as stylesheets.
if [[ $WITH_DEMO -eq 1 ]]; then
  for css in front-end/css2 front-end/css2-1 front-end/css2-2 front-end/css2-3 front-end/css/avenir; do
    [[ -f "$STAGE/$css" ]] && aws s3 cp "$STAGE/$css" "s3://$BUCKET/$css" --region "$REGION" \
      --content-type 'text/css; charset=utf-8' --cache-control 'public, max-age=300' >/dev/null
  done
fi
aws cloudfront create-invalidation --distribution-id "$DIST_ID" --paths '/*' >/dev/null

echo "Done. Widget embed snippet for another site:"
cat <<SNIP
  <link rel="stylesheet" href="$SITE_URL/widget/neu-widget.css">
  <script src="$SITE_URL/widget/neu-widget.js" defer></script>
SNIP
