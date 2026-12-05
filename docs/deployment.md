# Deploying Neubie to production

The development system was built by hand in the AWS console. `template.yaml`
describes the same system as one CloudFormation (AWS SAM) stack, so production
can be created, updated and torn down with a few commands. It is a **separate**
stack: deploying it does not change or delete the console-built development
resources (`amccp1clpb...` API, its buckets, index and Lambdas).

What the stack creates:

| Part | Resource |
|---|---|
| Raw documents | S3 bucket `neubie-<stage>-documents-<account>` (private, versioned, HTTPS only) |
| Vectors | S3 Vectors bucket with the `neubie-documents` and `neubie-answer-cache` indexes (1024-d, cosine) |
| Guardrail | Bedrock guardrail with the narrowed denied topics from [guardrail-denied-topics.md](guardrail-denied-topics.md), or your existing one |
| API | HTTP API: public `POST /query` and `POST /feedback`; admin-only `GET /upload-url`, `GET`/`DELETE /documents`, `GET /feedback`, `GET /admin/*` |
| Admin sign-in | Lambda authorizer that checks `X-Admin-Token` against an SSM SecureString |
| Functions | query, ingestion, upload-url, documents, feedback, admin-reports, authorizer (Python 3.12, arm64) |
| Feedback | DynamoDB table with TTL (`FeedbackRetentionDays`) and point-in-time recovery |
| Hosting | Private S3 bucket + CloudFront for the widget, the admin panel and (optionally) the demo site |
| Safety nets | Per-route throttling, CORS limited to your sites, log retention, e-mail alarms, monthly budget |

## Before you deploy (one time)

1. **Tools.** AWS CLI v2 signed in to the target account, AWS SAM CLI, Python 3.12.
2. **Region.** Use `us-east-1` (the `us.` inference profile for Claude Sonnet 4.6
   only works in US regions, and S3 Vectors must be available in the region).
3. **Model access.** Bedrock console → *Model access*: enable
   **Claude Sonnet 4.6** and **Cohere Embed Multilingual v3** in that region.
4. **Raise the Claude quota.** The development account has 10 Sonnet requests per
   minute. One student question uses 1 to 3 Claude calls (follow-up rewrite,
   answer, fallback), so 10/min serves only a handful of students at once.
   Service Quotas → Amazon Bedrock → search "Claude Sonnet 4.6" (on-demand and
   cross-region requests/tokens per minute) → request an increase sized for your
   expected traffic. Then set `QueryRateLimit`/`QueryBurstLimit` to match.
5. **Admin token.** Create a long random token and store it as a SecureString
   (never commit it, never put it in the page):

   ```bash
   TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
   aws ssm put-parameter --region us-east-1 --name /neubie/prod/admin-token \
     --type SecureString --value "$TOKEN"
   echo "$TOKEN"   # give this to the admins through a password manager
   ```

   To rotate it later, run the same command with `--overwrite`. Old sessions stop
   working within about 10 minutes.

## Deploy the backend

```bash
sam build
sam deploy --guided --stack-name neubie-prod --region us-east-1 --capabilities CAPABILITY_IAM
```

Answer the prompts (the defaults are fine except where noted):

| Parameter | Value |
|---|---|
| `Stage` | `prod` |
| `AdminTokenParameterName` | `/neubie/prod/admin-token` |
| `AlertEmail` | the team's shared e-mail |
| `ExtraAllowedOrigins` | the site that will embed the widget, e.g. `https://neu.edu.ph` (leave empty if only the CloudFront site uses it) |
| `ExistingGuardrailId` / `ExistingGuardrailVersion` | empty to create a new guardrail, or the ID and version (number) of the one you already tested |
| `SampleDataPattern` | `mock` while mock documents are loaded; empty once only real documents are |

Save the answers to `samconfig.toml` when asked (it is git-ignored), so later
updates are just `sam build && sam deploy`.

After it finishes:

- **Confirm the SNS e-mail** AWS sends to `AlertEmail`, or alarms will not arrive.
- Note the outputs `ApiUrl` and `SiteUrl` (`sam list stack-outputs --stack-name neubie-prod`).

## Deploy the website files

```bash
scripts/deploy_site.sh --stack neubie-prod --region us-east-1            # widget + admin panel
scripts/deploy_site.sh --stack neubie-prod --region us-east-1 --with-demo-site   # also the mock NEU site
```

The script copies the widget and admin panel into the site bucket, points them
at the stack's API, and refreshes CloudFront. Pages:

- `<SiteUrl>/` : a plain page with the chat widget
- `<SiteUrl>/admin/index.html` : admin panel (sign in with the admin token)
- `<SiteUrl>/front-end/main/index.htm` : demo site (only with `--with-demo-site`)

To put Neubie on another website (that site's origin must be in
`ExtraAllowedOrigins`), add before `</body>`:

```html
<link rel="stylesheet" href="<SiteUrl>/widget/neu-widget.css">
<script src="<SiteUrl>/widget/neu-widget.js" defer></script>
```

The widget shows a short privacy line under the message box linking to
`privacyUrl` (default `https://neu.edu.ph/main/notice`). A host page can change it:
`<script>window.NeuWidgetConfig = { privacyUrl: '...' };</script>` before the widget script.

## Load the knowledge base

1. Sign in to the admin panel and upload the documents (PDF, DOCX, TXT or MD, up
   to 25 MB each). The crawler output in `neu_crawler/data/neu/_ingest/` is ready
   for upload (`python neu_crawler/main.py`).
2. Check **System & logs → Failed ingestions** is empty. Scanned PDFs without a
   text layer are skipped (Textract support is still planned).
3. When only real NEU documents are loaded, redeploy with `SampleDataPattern=""`
   so answers stop adding the "sample data" note.

## Verify before announcing

Run each of these against the production URLs:

```bash
API=<ApiUrl>
# Public chat works and CORS is limited to your sites
curl -s -X POST "$API/query" -H 'Content-Type: application/json' -H "Origin: <SiteUrl>" \
  -d '{"query":"What are the admission requirements?"}' -i | head -20
# Admin routes refuse requests without the token (expect 401) or with a wrong one (expect 403)
curl -s -o /dev/null -w '%{http_code}\n' "$API/documents"
curl -s -o /dev/null -w '%{http_code}\n' -H 'X-Admin-Token: wrong' "$API/documents"
```

Then re-run the evaluation against the production index (set
`VECTOR_BUCKET_NAME`/`VECTOR_INDEX_NAME` in `.env` to the stack outputs and
`neubie-documents`):

```bash
python evaluation/retrieval_test.py evaluation/test_questions.csv --k 5 --label prod
python evaluation/cache_threshold_test.py evaluation/cache_pairs.csv lambdas/query/lambda_function.py --threshold 0.05 --fp-top-n 2 --label prod
```

and ask the guardrail test questions in [guardrail-denied-topics.md](guardrail-denied-topics.md).

## Launch checklist

Code and infrastructure (done in this repository):

- [x] Whole stack in `template.yaml`, validated with `cfn-lint`
- [x] Admin authorizer source in the repo; fails closed and refuses short tokens
- [x] `GET /feedback` implemented for the admin Feedback tab
- [x] Upload URL only for PDF/DOCX/TXT/MD, size-limited, file name sanitised, errors not leaked
- [x] CORS limited to the stack's site and `ExtraAllowedOrigins`
- [x] Throttling on the public routes; ingestion concurrency capped
- [x] Log retention, alarms (errors, slow answers, failed ingestion, API 5xx), monthly budget
- [x] `?api=` override in the demo config only works on localhost
- [x] Privacy line with a link under the chat box
- [x] CI runs the tests and the template lint on every pull request

Your team (needs the AWS account or the university):

- [ ] Bedrock model access enabled in the production region
- [ ] Claude Sonnet 4.6 quota increase requested and approved
- [ ] Admin token created in SSM and shared with admins securely
- [ ] `sam deploy` done, SNS e-mail confirmed
- [ ] `deploy_site.sh` done
- [ ] Real NEU documents uploaded, no failed ingestions, `SampleDataPattern` cleared
- [ ] Evaluation re-run on production and results recorded
- [ ] NEU approval: the privacy notice covers the chatbot (stored ratings, 180-day
      retention) and the site owner agrees to embed the widget
- [ ] `LOG_CONTENT` left at `0`

## Updating and rolling back

- Code or settings change: `sam build && sam deploy`. Website change: `scripts/deploy_site.sh ...`.
- Roll back a bad deploy: redeploy the previous git commit the same way.
- Guardrail change: edit it in the console, create a version, then redeploy with
  `ExistingGuardrailId`/`ExistingGuardrailVersion` (or update the template's
  guardrail section and redeploy).
- Delete the stack: `sam delete --stack-name neubie-prod`. Empty the S3 buckets
  first. The feedback table is kept on purpose (`DeletionPolicy: Retain`).
