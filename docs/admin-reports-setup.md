# Admin reports setup

The admin panel's **System & logs** page calls three routes. They are served by
one Lambda, `lambdas/admin_reports/lambda_function.py`, which reads the
CloudWatch logs the other Lambdas already write. No database is added.

| Route | Shows | Read from |
| --- | --- | --- |
| `GET /admin/failed-ingestions` | Documents the ingestion Lambda failed on, or skipped because no text came out | Ingestion Lambda log (`FAILED processing ...`, `No text extracted from ...`) |
| `GET /admin/unanswered-questions` | Questions that got the "no information" fallback or were blocked, with the reason and, for blocked ones, the denied topic | Query Lambda log (`UNANSWERED {...}` lines) |
| `GET /admin/audit-logs` | Documents uploaded (processed) and deleted | Ingestion Lambda log (`Processing s3://...`) and documents Lambda log (`AUDIT {...}`) |

Every route accepts `?days=N` (1 to 90, default 30) and returns
`{"days", "count", "items", "truncated"}`; the unanswered report also returns
`byReason`. Reports cover only what was logged after the new query and
documents code was deployed, and only as far back as each log group keeps logs.

Privacy: the unanswered report shows the student's question text (after the
guardrail masks personal details, at most 300 characters). Questions blocked for
personal information are never logged with their text. To log only reasons, set
`LOG_UNANSWERED_QUESTIONS=0` on the query Lambda. This is separate from
`LOG_CONTENT`, which should still be `0` for real students.

## Console steps

### 1. Deploy the updated query and documents code

1. Lambda console, query function: paste the new
   `lambdas/query/lambda_function.py`, choose **Deploy**.
2. Lambda console, documents function (the one behind `GET/DELETE /documents`):
   paste the new `lambdas/documents/lambda_function.py`, choose **Deploy**.

### 2. Create the admin-reports Lambda

1. Lambda console, **Create function**, **Author from scratch**. Name
   `neubie-admin-reports`, runtime Python 3.12 (or the same version as the
   other functions), keep "Create a new role with basic Lambda permissions".
2. Paste `lambdas/admin_reports/lambda_function.py` into the editor and choose
   **Deploy**.
3. **Configuration**, **General configuration**, **Edit**: timeout 20 seconds.
4. **Configuration**, **Environment variables**, **Edit**, add:

   | Key | Value |
   | --- | --- |
   | `INGESTION_LOG_GROUP` | `/aws/lambda/<ingestion function name>` |
   | `QUERY_LOG_GROUP` | `/aws/lambda/<query function name>` |
   | `DOCUMENTS_LOG_GROUP` | `/aws/lambda/<documents function name>` |

   The exact names are listed under CloudWatch, **Log groups**.

### 3. Let it read those logs

**Configuration**, **Permissions**, click the role name. In IAM choose
**Add permissions**, **Create inline policy**, **JSON**, paste this (fill in the
region, account ID and the three function names), and save it as
`read-neubie-logs`:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": "logs:FilterLogEvents",
    "Resource": [
      "arn:aws:logs:<region>:<account-id>:log-group:/aws/lambda/<ingestion function name>:*",
      "arn:aws:logs:<region>:<account-id>:log-group:/aws/lambda/<query function name>:*",
      "arn:aws:logs:<region>:<account-id>:log-group:/aws/lambda/<documents function name>:*"
    ]
  }]
}
```

### 4. Add the three routes behind the admin authorizer

In API Gateway, open the API that serves `/documents` (the one at
`https://amccp1clpb.execute-api.us-east-1.amazonaws.com`). For each of
`/admin/failed-ingestions`, `/admin/unanswered-questions` and `/admin/audit-logs`:

1. **Routes**, **Create**, method `GET`, the path above, **Create**.
2. Select the new route, **Attach integration**, **Create and attach an
   integration**, type **Lambda function**, choose `neubie-admin-reports`.
   (For the second and third routes, pick the existing integration.)
3. Select the route again, **Attach authorization**, choose the same authorizer
   that protects `/documents`.

If the stage does not auto-deploy, choose **Deploy** for the `$default` stage.

### 5. Check it

Open the admin panel, sign in, go to **System & logs**, and choose
**Refresh reports**. All three should say "Connected". Without the admin token,
the routes must answer 401 or 403.
