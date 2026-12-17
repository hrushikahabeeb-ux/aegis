# AegisCI: Autonomous Self-Healing CI/CD Pipeline Agent (PS-3)

When a GitHub Actions pipeline fails, AegisCI reads the logs, finds the root cause, writes a minimal fix, and waits for a human to approve it. After approval it opens and merges the pull request, then watches the re-run until the pipeline is green.

The human's job shrinks to reviewing one small, validated diff.

![GitHub incident healed](docs/screenshots/github-incident-healed.png)

## How it works

```mermaid
flowchart LR
    GH[GitHub Actions<br/>workflow_run failed] -- signed webhook --> API[FastAPI]
    API --> O[observe<br/>fetch + sanitise logs]
    O --> D[diagnose<br/>Gemini structured output<br/>risk score]
    D --> P[patch<br/>one-file fix<br/>static validation]
    P --> H{{approval<br/>LangGraph interrupt}}
    H -- approve --> A[act<br/>branch, PR, merge]
    A --> V[verify<br/>watch the re-run]
    V --> OK([healed])
    H -- reject --> E([escalate / roll back])
    D -. low confidence .-> E
    P -. validation failed .-> E
    V -. still red .-> E
    API <-- SSE + WebSocket --> UI[React dashboard]
```

| | |
|---|---|
| **Agent** | LangGraph state machine with 7 nodes. Every run is checkpointed to SQLite, so a run paused for approval survives a server restart. |
| **Human in the loop** | Nothing merges until someone presses and holds **Hold to Merge & Deploy** (or rejects). The decision, actor and time go into the audit log. |
| **Safety** | Webhooks are HMAC-verified, and the agent ignores its own branches and commits so it never loops. CI logs are treated as untrusted: prompt-injection lines and secrets are removed before the model sees them. Patches are limited to one file and blocked from protected paths, and must pass a syntax check and a secrets scan. |
| **Dashboard** | Live pipeline graph, the agent's reasoning step by step, root-cause card, risk meter and the diff with the fix highlighted. Refreshing the tab mid-run restores the same screen. |
| **Simulation mode** | Three realistic incidents that run through the same agent, database and event stream without GitHub or API keys, so the demo works offline. |

## Quick start (macOS)

Requires Python 3.11+ and Node.js 20.19+ (`brew install python@3.12 node`).

```bash
make setup      # backend virtualenv + npm install + .env files
make dev        # backend on :8000, dashboard on :5173
```

Open http://localhost:5173. In the top bar, switch from **Simulated** to **Live**, pick a scenario and press **Inject Failure**.

## Demo script (about 3 minutes)

1. **Show the app (Simulated, offline).** Press `S` for stage mode on a projector. Press `1`: the Unit Tests stage fails and the agent analyses the logs. Point at the 2,147 log lines reduced to the 17 that matter, the root-cause card, the LOW risk score and the highlighted one-line fix.
2. **Hold to Merge & Deploy.** The PR branches off, the pipeline re-runs green, and the graph shows *Recovered in 00:1x* against a manual median of 2h 14m.
3. **Switch to Live.** The same dashboard now runs on the backend: a LangGraph thread with checkpoints in SQLite. Press `3` (Dockerfile misconfig, HIGH risk), then **refresh the browser** while it waits for approval: the screen comes back exactly as it was. Press **Reject** to show the rollback path.
4. **Real GitHub incident (if keys are set up).** Push a demo-breaking commit (see `backend/demo_repo_template`). The dashboard shows the real repository, commit, logs, model diagnosis and diff. Approve it and show the merged PR on GitHub.

Shortcuts: `1` `2` `3` inject · `R` reset · `S` stage mode · `Space` pause (simulated) · `Cmd+K` command palette.

## Using real GitHub and Gemini

1. Put your keys in `backend/.env` (created by `make setup`): `GITHUB_TOKEN`, `GITHUB_WEBHOOK_SECRET`, `GEMINI_API_KEY`. Never commit this file; it is in `.gitignore`.
2. Push `backend/demo_repo_template/` to a new GitHub repository.
3. Verify everything before you present:
   ```bash
   make live-check ARGS="--repo <you>/<demo-repo>"
   ngrok http 8000
   make live-check ARGS="--repo <you>/<demo-repo> --webhook-url https://<ngrok-domain>/api/webhooks/github"
   ```
4. Add the webhook in the repository settings (payload URL `https://<ngrok-domain>/api/webhooks/github`, content type `application/json`, your secret, event **Workflow runs** only).

`backend/README.md` lists the exact token permissions and every setting.

## Tests

```bash
make test       # backend + frontend
make e2e        # browser tests (downloads Playwright's Chromium once)
```

| Suite | What it proves |
|---|---|
| Backend: 61 tests (`backend/tests`) | Webhook signatures and loop prevention; the full live GitHub path end to end against an in-memory GitHub and LLM; prompt-injection stripping; path-traversal and protected-file guards; validators for every file type; all three scenarios to healed; reject; rollback; SSE and WebSocket replay; approving a paused run after a full restart. Runs on Python 3.11, 3.12 and 3.13. |
| Frontend: 7 unit tests + type-check + production build + lint | The live-incident overlay: real data replaces scripted text, and nothing scripted leaks into a real incident. |
| Browser end to end: 6 tests (`e2e/`) | The real dashboard driven against the real backend in Chromium: offline mode; live heal via press-and-hold; reject; refresh mid-run then approve from the command palette; reset; a signed GitHub webhook rendering the real diagnosis, diff and PR. Fails on any browser console error. |

`make live-check` is the final check against the real GitHub and Gemini APIs with your own keys.

## Repository layout

```
backend/     FastAPI + LangGraph agent, GitHub/LLM services, SQLite, tests, demo repo template
frontend/    React 19 + TypeScript dashboard (Vite, Tailwind, Framer Motion)
e2e/         Playwright browser tests for the whole system
docs/        screenshots
Makefile     setup, dev, test, e2e, live-check
```

## Screenshots

| | |
|---|---|
| ![Awaiting approval](docs/screenshots/live-unit-test-awaiting.png) | ![Healed](docs/screenshots/live-unit-test-healed.png) |
| Approval gate with the diagnosis and the one-line fix | Healed: PR merged, pipeline green |
| ![GitHub incident](docs/screenshots/github-incident-awaiting.png) | ![Rejected](docs/screenshots/live-missing-dep-rejected.png) |
| A real GitHub incident: real repo, logs, diagnosis and diff | Reject path: nothing is merged |

## Honest scope

- Simulation mode replays scripted agent narration, including the "sandbox" tool lines in the three scenarios. The agent graph, approval checkpoint, validator, database and event stream behind it are real.
- In live mode the agent validates patches statically (syntax, scope, secrets, Dockerfile semantics). Proof that the fix works comes from the real CI re-run, which the `verify` node waits for before reporting the pipeline healed.
