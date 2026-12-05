# Neubie API

The demo website (`front-end/main/`) and the standalone widget
(`widget/neu-widget.js`) both call the deployed query Lambda through API Gateway.
There is one chat API: `POST /query`, whose source is `lambdas/query/lambda_function.py`.

```text
Widget (widget/neu-widget.js, on every front-end page)
  -> POST https://amccp1clpb.execute-api.us-east-1.amazonaws.com/query
  -> Lambda (lambdas/query/lambda_function.py)
       input guardrail -> answer cache -> Cohere embedding -> S3 Vectors search
       -> Claude answer -> output guardrail (grounding) -> answer cache store
  -> JSON reply to the widget
```

The widget's default `apiBase` is the URL above. A page can override it with
`window.NeuWidgetConfig = { apiBase: '...' }`, or with `?api=<url>` on a locally served demo
site (see `front-end/main/assets/scripts/neu-widget-config.js`). `?mock=1` serves
canned replies without calling AWS.

## Request

`POST /query` with `Content-Type: application/json`:

```json
{
  "query": "What are the admission requirements?",
  "history": [
    {"role": "user", "content": "Hello"},
    {"role": "assistant", "content": "Hi! What would you like to know about NEU?"}
  ]
}
```

- `query`: required, non-empty string, at most 500 characters (`MAX_QUERY_CHARS`).
- `history`: optional. Only the last 6 entries are used (`MAX_HISTORY_MESSAGES`),
  each trimmed to 1,000 characters (`MAX_HISTORY_CHARS`). Invalid entries are
  dropped; the API never stores history.

## Response

Always JSON. Success is HTTP 200 with an `answer`, plus these optional flags:

| Field | Meaning |
| --- | --- |
| `answer` | The reply to show the student |
| `cached` | `true` when served from the answer cache |
| `blocked` | `true` when a guardrail stopped the question or the answer |
| `fallback` | `true` when no relevant university information was found |
| `needsSupport` | `true` when the widget should show its "Contact university support" link |

Invalid input returns HTTP 400 with `{"error": "..."}`. Unexpected failures
return HTTP 500 with `{"error": "Something went wrong", "answer": "<safe message>"}`.
Internal details are only logged to CloudWatch.

## Environment variables

Required: `VECTOR_BUCKET_NAME`, `VECTOR_INDEX_NAME`, `GUARDRAIL_ID`,
`GUARDRAIL_VERSION`. Optional, with defaults in the code: `CHAT_MODEL_ID`,
`EMBED_MODEL_ID`, `TOP_K`, `FETCH_K`, `MAX_DISTANCE`, `RELATIVE_MARGIN`,
`MAX_PER_TABLE`, `CACHE_INDEX_NAME`, `CACHE_ENABLED`, `CACHE_MAX_DISTANCE`,
`CACHE_TTL_DAYS`, `LOG_CONTENT`, `SAMPLE_DATA_PATTERN`. See
[answer-cache-setup.md](answer-cache-setup.md) for the cache and
[guardrail-denied-topics.md](guardrail-denied-topics.md) for the guardrail.

`SAMPLE_DATA_PATTERN` (default `mock`): passages from documents whose file name
matches it are labelled as sample data, and the answer then says the names,
rooms, contacts or fees are sample data to confirm with NEU. Set it to an empty
value once the real university documents replace the mock ones.

## Deploying a code change

1. In the Lambda console, open the query function and paste the new
   `lambdas/query/lambda_function.py` into the code editor (it only needs the
   boto3 bundled with the Python runtime), then choose **Deploy**.
2. Send one test question to the endpoint above and check the CloudWatch log.

## Run the tests

```bash
python3 -m pytest -q tests
python3 tests/check_demo_routes.py
```

The tests mock AWS. A real request is still needed to confirm IAM, the models,
the guardrail and CORS.
