# Neubie widget demo

Run from the repository root:

```powershell
python widget/serve_demo.py
```

Open `http://127.0.0.1:8000/demo.html?mock=1` for UI testing without AWS calls.
Remove `?mock=1` to call the existing `/query` API. The allowlisted demo server
serves the widget assets and public files in `front-end`; it does not serve `.env` or repository secrets.

## Testing on a phone

Connect your PC and phone to the same private Wi-Fi. Start the allowlisted server
with `python widget/serve_demo.py --host 0.0.0.0 --port 8002`, then use `ipconfig`
to find the PC's Wi-Fi IPv4 address. On the phone, open
`http://YOUR-PC-IP:8002/front-end/main/index.htm?mock=1` for sample replies;
remove `?mock=1` for AWS answers. Do not use `127.0.0.1` on the phone: that refers
to the phone itself. Stop the server with Ctrl+C when finished. Clipboard APIs
can be unavailable over plain LAN HTTP; deployed HTTPS should be tested too.

Check portrait and landscape, keyboard visibility, scrolling long answers,
feedback buttons, close/reopen, and navigation between local pages.

## HITL controls

- Each successful API reply has an outline-icon toolbar with copy, read aloud, helpful/unhelpful, and expand controls. Copy uses the browser clipboard and reports failures when clipboard access is unavailable. The greeting, typing
  indicator, and error messages cannot be rated.
- Read aloud uses browser speech synthesis and stops when the chat closes. Expand toggles a larger chat panel that stays within the viewport. Citation chips remain hidden.
- Users may change a rating; the selected state is accessible through
  `aria-pressed`. Ratings are held in memory for this session, capped at 100.
- The bubbling `neu:feedback` event includes `responseId`, `query`, `answer`,
  `sources`, `rating` (`up`/`down`), and `createdAt`. The demo console counts these
  events. Live mode submits ratings to `POST {apiBase}/feedback` with an in-memory
  session ID. Save failures restore the previous selection and allow retry. Mock
  mode intercepts both query and feedback requests without contacting AWS.
- Support appears for backend `needsSupport: true`, `confidence: 'low'`, or
  `status: 'fallback'`, and recognized fallback phrases from the older backend.
  This text recognition is not a calculated model confidence score.
- Support also appears on failed API requests and when a user marks a reply
  unhelpful. It opens NEU's official contact directory, rather than creating a
  ticket or claiming a staff member has been notified.

Override the support destination before loading the script:

```html
<script>
  window.NeuWidgetConfig = {
    supportUrl: 'https://neu.edu.ph/main/contact-us'
  };
</script>
```

Use an HTTPS page or `mailto:` URL. The default is the
[NEU contact directory](https://neu.edu.ph/main/contact-us).

## The emailed .env

This static widget does not load `.env`. Do not put it in `widget/`, upload it with
frontend assets, or paste secrets into `NeuWidgetConfig`. The browser only needs
the public API base URL. AWS credentials belong in private backend tooling or a
properly configured AWS profile. The repository ignores `.env`, but git-ignore
rules do not prevent a web server from exposing files.

Ask the sender which backend command reads the supplied `.env`; the current
widget demo requires none. Do not commit the file or share its secret values.

## Mock university website

The homepage at `front-end/main/index.htm` loads the shared `widget/neu-widget.css`
and `widget/neu-widget.js`. Its public configuration is in
`front-end/main/assets/scripts/neu-widget-config.js`.

With the server running, open:
- `http://127.0.0.1:8000/front-end/main/index.htm?mock=1` for sample replies.
- `http://127.0.0.1:8000/front-end/main/index.htm` for the existing AWS `/query` API.

For VS Code Live Server, open the repository root as the workspace so both
`front-end/` and `widget/` are available. Add `?mock=1` to the homepage URL for
mock replies, or `?api=https://YOUR-API-BASE` to override the public API base.

## Interactive Neubie mascot

The launcher shows an animated 3D Neubie built from separate layers (antenna,
head, both arms, both legs, body) with a live glowing face drawn in SVG.

- **Faces** - neutral, happy, wink, love, surprised, sad, oops, think, sleepy,
  talking and curious. He blinks and his eyes and head follow the mouse.
- **Reactions** - the existing `react()` calls in `neu-widget.js` drive him.
  Hover greets with a hop and wave, opening chat is a hop, answers get a nod,
  thumbs-up is a cheer with heart eyes, thumbs-down droops with a sad face,
  closing waves goodbye. Waiting for an answer shows a thinking pose.
- **Idle** - every 14 to 26 seconds he waves and says a short line, looks around,
  taps a foot, stretches or dances. After 60 seconds without mouse movement he
  dozes off and wakes when the mouse moves.
- Reduced-motion preferences stop all movement but keep expressions.

Files, all loaded by `neu-widget.js` from beside itself (host pages need no change):

- `neubie-rig.css` - rig layout, poses and keyframes
- `neubie-motion.js` - builds the rig, drives faces, idle routines and sleep
- `assets/neubie/neubie-l-*.png` - the seven layer images

Deploy them next to `neu-widget.js`. If any of them fails to load, the classic
SVG mascot (logo face with SVG body) stays in place, so the widget never shows a
broken launcher. To force the classic mascot:

```html
<script>
  window.NeuWidgetConfig = { mascot: 'svg' };
</script>
```

The header avatar still uses `assets/neubie-logo-head.png`.
