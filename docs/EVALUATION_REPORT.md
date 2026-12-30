# Verification

Run the backend unit suite and frontend build using the [development commands](../README.md#development-and-troubleshooting). The backend suite exercises upload validation, account-scoped operations, memory processing, and chat behavior with mocked services.

With the API running from the documented setup, run the live API smoke check from the project root.

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m app.evaluation.run_eval
```

The harness checks chat model status, unauthenticated access to workspace routes, and the OpenAPI route inventory. It writes results to the ignored `data/ops/eval_results.json` file. Live Bedrock replies, file retrieval quality, and authenticated multi-user behavior require separate verification with disposable accounts.
