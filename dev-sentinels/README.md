# DevSentinels

DevSentinels is an automated pull request review service built with FastAPI,
LangGraph, and Gemini. It analyzes pull request diffs for bugs, security issues,
and refactoring opportunities, then formats the findings as Markdown for GitHub.

## Features

- HMAC-SHA256 verification for GitHub webhook requests
- LangGraph review workflow with bug, security, and refactoring perspectives
- Optional structured single-call review to reduce request volume
- Retry with exponential backoff and automatic Gemini model fallback
- Local CLI for reviewing diff files or uncommitted changes
- Markdown summaries that can be posted to GitHub PRs

## Setup

Use Python 3.10 or newer. Create and activate a virtual environment, then install
the application and test dependencies:

```bash
python -m venv .venv
```

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

```bash
# macOS/Linux
source .venv/bin/activate
```

```bash
python -m pip install -r requirements.txt
```

Configure environment variables directly or in a local `.env` file:

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | Yes | — | Google Gemini API key |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Primary Gemini model |
| `GEMINI_FALLBACK_MODEL` | No | `gemini-3.5-flash` | Model tried after primary model failures |
| `LLM_MAX_RETRIES` | No | `3` | Attempts per model, from 1 to 6 |
| `REVIEW_MODE` | No | `multi_agent` | `multi_agent` or `single_call` |
| `GITHUB_TOKEN` | For GitHub integration | — | Token with permission to read PRs and post comments |
| `GITHUB_WEBHOOK_SECRET` | For webhook server | — | Secret used to verify GitHub webhook signatures |
| `APP_HOST` | No | `0.0.0.0` | API bind address |
| `APP_PORT` | No | `8000` | API port |
| `DEBUG` | No | `false` | Debug mode |

`multi_agent` runs three specialized model calls. `single_call` requests a
structured response containing all three review sections in one model call.

## Local CLI review

From this directory, review a unified diff file:

```bash
python -m app.cli review --diff-file path/to/change.diff
```

Or review changes returned by `git diff` in the current repository:

```bash
python -m app.cli review
```

Both CLI modes require `GEMINI_API_KEY`, but do not require GitHub credentials,
a webhook server, or ngrok.

## Run the API

For GitHub webhook processing, configure the GitHub variables and start the API:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Configure a GitHub **pull_request** webhook to send events to
`https://<your-host>/api/webhook/github`. For local webhook testing, expose the
server using a tunnel such as ngrok. Health check: `http://localhost:8000/health`.

## Tests

Run the tests from this directory:

```bash
python -m pytest
```

## Contributing

See the repository-root [contribution guide](../CONTRIBUTING.md).
