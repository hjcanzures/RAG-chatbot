# Answer cache: setup and checks

The query Lambda (`lambdas/query/lambda_function.py`) can reuse a past answer for a
first-turn question (no chat history) when **both** hold:

1. the new question's embedding is within `CACHE_MAX_DISTANCE` (default **0.05**,
   cosine distance) of a cached question, and
2. retrieval returns the same top `CACHE_FP_TOP_N` (default 2) chunks, with the
   same text, as when the answer was cached.

A hit skips the Claude answer call and the output guardrail. The input guardrail
always runs. If the cache index is missing or errors, the Lambda answers normally.

What is never cached: follow-ups (any history), questions where the input guardrail
masked personal info, replies to rude messages, clarifying questions, answers the
output guardrail blocked or masked, and fallback/no-results replies. The student's
question text is not stored, only its embedding, the answer, the chunk fingerprint
and a timestamp.

Editing a document changes its chunk text, so old answers stop matching on their
own. Entries also expire after `CACHE_TTL_DAYS` (default 7).

## 1. Create the cache index (once)

Use the same vector bucket as your document index. `answer` must be
non-filterable because answers can exceed the 2 KB filterable-metadata limit.

```bash
aws s3vectors create-index \
  --vector-bucket-name <YOUR_VECTOR_BUCKET> \
  --index-name neubie-answer-cache \
  --data-type float32 \
  --dimension 1024 \
  --distance-metric cosine \
  --metadata-configuration '{"nonFilterableMetadataKeys":["answer"]}'
```

1024 and cosine match Cohere Embed Multilingual v3 and the distances the threshold
test measures.

## 2. Lambda permissions

Add to the query Lambda's role:

```json
{
  "Effect": "Allow",
  "Action": ["s3vectors:QueryVectors", "s3vectors:GetVectors", "s3vectors:PutVectors"],
  "Resource": "arn:aws:s3vectors:<REGION>:<ACCOUNT_ID>:bucket/<YOUR_VECTOR_BUCKET>/index/neubie-answer-cache"
}
```

## 3. Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `CACHE_INDEX_NAME` | empty (cache off) | `neubie-answer-cache` |
| `CACHE_ENABLED` | `1` | `0` turns the cache off without removing the index name |
| `CACHE_MAX_DISTANCE` | `0.05` | Raise only after re-running the threshold test |
| `CACHE_FP_TOP_N` | `2` | Chunks in the fingerprint; must match `--fp-top-n` |
| `CACHE_TTL_DAYS` | `7` | Entry lifetime |

Deploy the updated `lambda_function.py`.

## 4. Check it

Offline (no AWS): `python3 tests/test_query_answer_cache.py`

Against AWS, before deploying or after changing documents/chunking:

```bash
python evaluation/cache_threshold_test.py evaluation/cache_pairs.csv \
    lambdas/query/lambda_function.py --threshold 0.05 --fp-top-n 2 --label v2
```

It should exit 0 with no margin warning. In CloudWatch, look for `CACHE HIT`,
`CACHE MISS: nearest=...` and `CACHE STORED`. Hit responses carry `"cached": true`.

## Why 0.05

In `results_cache_v1.csv`, 0.15 wrongly served N20 (cheating first vs second time,
distance 0.081) and N19 (BSIT tuition vs enrollment fee, 0.110). Both share the
same top chunks, so the fingerprint cannot block them. 0.05 has zero false hits and
keeps the test's 0.03 safety margin below N20. The trade-off is a low semantic hit
rate (mostly repeats and near-identical wording); a missed hit only costs one
model call, a false hit shows a student a wrong answer.
