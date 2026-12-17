# AegisCI Backend

Autonomous self-healing CI/CD agent (PS-3). A failed GitHub Actions run arrives as a signed webhook. A durable LangGraph agent then reads the logs, diagnoses the root cause, drafts and validates a one-file patch, and pauses for human approval. After approval it opens and merges a pull request, then watches the re-run until the pipeline is green. Every step streams live to the AegisCI dashboard.

```
GitHub workflow_run (failure)
        |  HMAC-SHA256 verified, loop-guarded
        v
  observe --> diagnose --> patch --> approval --> act --> verify --> healed
     |           |           |      (interrupt)    |        |
     +-----------+-----------+----------+----------+--------+--> escalate (rolledback / escalated)
```

| Layer | Implementation |
|---|---|
| API and streaming | FastAPI, Server-Sent Events (dashboard), WebSockets (rich events) |
| Agent | LangGraph `StateGraph`, `interrupt()` for the approval gate, `AsyncSqliteSaver` with strict msgpack deserialisation |
| LLM | `google-genai` (`gemini-3.8-flash` by default) with structured JSON output, optional OpenAI fallback, retries with backoff |
| GitHub | PyGithub in `asyncio.to_thread`, `httpx` for log downloads, `X-GitHub-Api-Version: 2026-03-10` |
| Storage | SQLite in WAL mode: runs, stages, agent steps, CI log lines, audit log, LangGraph checkpoints |

## Quick start (simulation mode, no keys needed)

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # optional; every value has a safe default
uvicorn app.main:app --reload --port 8000
```

Open `http://localhost:8000/docs` for the interactive API, or check `http://localhost:8000/health`.

### Connect the dashboard

From the project root, `make setup && make dev` starts both. Or manually, in `../frontend`:

```bash
echo "VITE_AEGIS_API_URL=http://localhost:8000" > .env.local
npm install && npm run dev
```

Open `http://localhost:5173` and flip the top-bar switch from **Simulated** to **Live**. **Inject Failure**, **Hold to Merge & Deploy**, **Reject** and **Reset** now drive the backend. If the backend is down, the dashboard shows a toast and stays in simulation.

| Dashboard call | Backend |
|---|---|
| `GET /api/events` (EventSource) | SSE stream. **Reducer actions** (`start`, `stage`, `phase`, `step`, `patchReady`, `reset`) animate the UI. **Detail actions** carry the real incident: `run` (run id, repo, commit), `agentLog`, `logs`, `diagnosis`, `patch` (diff + validation checks) and `pr`. New connections first replay the current run, so refreshing mid-run restores the same screen. |
| `POST /api/simulate` `{"scenario_id", "speed"}` | Inject Failure in Live mode (uses the dashboard's playback speed) |
| `POST /api/runs/{runId}/approval` `{"decision": "approve" \| "reject"}` | Resumes the paused LangGraph thread. The dashboard sends the backend's run id. |
| `POST /api/simulate/reset` | Reset in Live mode |

For GitHub incidents the dashboard replaces its scripted scenario content with the streamed data: repository, commit, CI log, agent reasoning, diagnosis, risk, diff, validation results and PR link. Simulated runs keep the scripted presentation.

## Simulation mode

Simulation replaces only the outside world (GitHub logs, file contents, PR numbers) with fixtures. The LangGraph loop, approval interrupt, checkpoints, patch validator, database rows and event stream are the same code paths used for live GitHub incidents. The three scenarios are exported straight from the dashboard's `src/data/scenarios.ts`, so log counts, timings and diffs match the UI line for line.

| Scenario | Fails at | Fix | Risk |
|---|---|---|---|
| `unit-test` | Unit Tests | `src/auth/token_validator.py`: naive vs aware datetime | LOW 18 |
| `missing-dep` | Build | `requirements.txt`: add hash-pinned `orjson` | MEDIUM 46 |
| `dockerfile` | Docker Build | `Dockerfile:22`: stale `COPY --from` path | HIGH 71 |

```bash
curl -X POST localhost:8000/api/simulate -H 'content-type: application/json' \
     -d '{"scenario_id": "dockerfile", "speed": 1.5}'
curl localhost:8000/api/runs/4829                       # poll until status = awaiting_approval
curl -X POST localhost:8000/api/runs/4829/approve -H 'content-type: application/json' -d '{"actor": "judge"}'
curl -X POST localhost:8000/api/simulate/reset          # cancel in-flight runs, return dashboards to idle
```

`SIM_SPEED` (or `speed` per request) scales playback. Use `1.0` on stage so the agent's reasoning is readable.

## Live mode with a real GitHub repository

1. **Create the demo repository.** Push the contents of `demo_repo_template/` to a new GitHub repository. Its workflow has three jobs, `Build`, `Unit Tests` and `Docker Build`, which map onto the dashboard's stages.
2. **Create a fine-grained personal access token** scoped to that repository only:
   - Actions: Read
   - Contents: Read and write
   - Pull requests: Read and write
   - Issues: Read and write (only if `CREATE_ISSUE_ON_ESCALATION=true`)
   - Metadata: Read (granted automatically)
3. **Fill in `.env`:**
   ```
   GITHUB_TOKEN=github_pat_...
   GITHUB_WEBHOOK_SECRET=<a long random string>
   GEMINI_API_KEY=...
   ```
   Then restart the server. `/health` should report `"mode": "live"`.
4. **Expose the server:** `ngrok http 8000`.
5. **Add the webhook:** Repository settings, then Webhooks, then Add webhook.
   - Payload URL: `https://<your-ngrok-domain>/api/webhooks/github`
   - Content type: `application/json`
   - Secret: the same `GITHUB_WEBHOOK_SECRET`
   - Events: choose "Let me select individual events" and tick **Workflow runs** only.

   GitHub sends a `ping` first; the server answers `200`.
6. **Break the build.** Follow one of the `DEMO 1/2/3` hints in `app.py` or `Dockerfile` and push to `main`. When the workflow fails, the agent starts, the dashboard (in Live mode) animates, and the approval gate waits for you. After approval the agent opens `aegis-fix/run-<id>`, merges it with a squash commit, and polls the new workflow run until it is green.

### Safety and loop prevention

- Webhooks without a valid `X-Hub-Signature-256` are rejected (`401`). Without a configured secret the endpoint returns `503` and never accepts unsigned payloads.
- Runs on branches starting with `aegis-fix/`, commits containing the `[aegis-ci]` marker, redelivered workflow runs and AegisCI's own merge commits are all ignored. By default each head SHA gets one heal attempt (`MAX_HEAL_ATTEMPTS_PER_SHA`).
- CI logs are treated as untrusted input. ANSI codes and timestamps are stripped, and lines that look like prompt injection are replaced with a placeholder. Tokens and keys are redacted. The remaining error window is wrapped in `<untrusted_ci_log>` tags before reaching the model.
- Patches are limited to one file and pass a path-traversal guard. Protected files (`.env*`, keys, `.git/`, `CODEOWNERS`, and workflows unless `ALLOW_WORKFLOW_PATCHES=true`) are refused. A surgical-scope limit, per-type syntax checks (Python `ast`, YAML, JSON, TOML, requirements, Dockerfile including multi-stage `COPY --from` semantics) and a secrets scan on added lines also apply.
- Nothing merges without a human decision. Low confidence, infrastructure failures, failed validation, failed GitHub actions and failed verification all route to `escalate`.

## API reference

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | DB, checkpointer, LLM and GitHub configuration, active runs, subscriber counts |
| POST | `/api/webhooks/github` | GitHub `workflow_run` receiver |
| GET | `/api/runs` | Run history (`limit`, `offset`, `status`, `source`) |
| GET | `/api/runs/{id}` | Full run: diagnosis, risk, patch diff, validation checks, stages, agent steps |
| GET | `/api/runs/{id}/logs` | CI log lines grouped by stage (`stage`, `phase=original\|verify`) |
| GET | `/api/runs/{id}/audit` | Audit trail (who approved, PRs, merges) |
| GET | `/api/runs/{id}/events` | Replay buffer of WebSocket envelopes |
| POST | `/api/runs/{id}/approve` / `reject` | HITL decision `{"actor", "comment"}` |
| POST | `/api/runs/{id}/approval` | Dashboard form `{"decision": "approve" \| "reject"}` |
| POST | `/api/runs/{id}/rollback` | Awaiting run: reject. Healed run: revert PR (live) or simulated revert. |
| DELETE | `/api/runs` | Irreversible: delete all runs, logs, audit entries and checkpoints; IDs restart at 4829 |
| GET | `/api/scenarios` | The three simulation scenarios |
| POST | `/api/simulate` | `{"scenario_id", "speed"}` |
| POST | `/api/inject` | Dashboard form `{"scenario"}` |
| POST | `/api/simulate/reset` | Cancel in-flight runs and reset connected dashboards (history kept) |
| GET | `/api/events` | SSE stream for the dashboard |
| WS | `/ws/live` | Every event for every run; replays the current run on connect |
| WS | `/ws/runs/{run_id}` | One run's events; replays its buffer on connect |

### WebSocket envelope

```json
{"event": "patch", "run_id": 4829, "seq": 57, "ts": "2026-12-17T15:20:12.293Z", "replay": false,
 "data": {"file": "Dockerfile", "title": "fix(docker): copy venv from builder WORKDIR",
          "additions": 1, "deletions": 1, "unified_diff": "...",
          "lines": [{"kind": "del", "oldNo": 22, "text": "COPY --from=builder /app/.venv /app/.venv"}]}}
```

Events: `hello`, `run.created`, `run.phase`, `stage.update`, `log.line`, `agent.step`, `agent.log`, `diagnosis`, `validation`, `patch`, `approval.requested`, `approval.decided`, `pr.opened`, `pr.merged`, `pr.reverted`, `run.completed`, `run.escalated`, `run.error`, `issue.opened`, `reset`, `ping`, `pong`. Send `{"type": "ping"}` for a `pong`, or `{"type": "replay", "run_id": 4829}` to replay a run on demand.

## Durability

Each run is a LangGraph thread checkpointed in `data/checkpoints.sqlite`. A run paused at the approval gate survives a server restart and can be approved afterwards. On startup, runs that were mid-flight resume from their last checkpoint. The `act` node is idempotent: it will not open a second PR or merge twice.

## Tests

```bash
pytest -q
```

61 tests cover:

- **Webhooks:** signatures, event filtering, loop prevention, redelivery, and the full live path against an in-memory GitHub and LLM (diagnose, patch, PR, merge, verify). A prompt-injection line in the CI log is shown never to reach the model.
- **Security:** traversal, protected files, sanitisation, secrets.
- **Validator:** every file type, surgical scope, diff numbering.
- **Simulation:** all three scenarios to healed with diffs matching the dashboard; reject; rollback; ID drift; superseding runs; purge; SSE replay; WebSocket streaming and replay; approving a paused run after a full restart.

Verified on Python 3.11, 3.12 and 3.13.

## Docker

```bash
docker compose up --build        # reads .env if present, persists SQLite in the aegisci-data volume
```

## Configuration

All settings are environment variables; see `.env.example`. The most useful ones:

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_MODEL` | `gemini-3.8-flash` | Primary model |
| `LLM_PROVIDER` | `gemini` | `openai` makes OpenAI primary and Gemini the fallback |
| `AUTO_MERGE` | `true` | `false` leaves the approved PR open and verifies the fix branch |
| `MIN_CONFIDENCE` | `55` | Below this the agent escalates instead of patching |
| `ALLOW_WORKFLOW_PATCHES` | `false` | Let the agent edit `.github/workflows/*` (the PAT then needs Workflows: write) |
| `SIM_SPEED` | `1.0` | Simulation playback speed |
| `RUN_ID_START` | `4829` | First run ID on an empty database |

If the dashboard's `scenarios.ts` changes, regenerate the backend copy with `scripts/export_scenarios.sh ../frontend`.

## Project layout

```
app/
  main.py               lifespan (DB, checkpointer, services, crash recovery), CORS, routers, error handlers
  config.py             typed settings
  database.py           async SQLAlchemy models, WAL pragmas, run-ID seeding
  schemas.py            REST, WebSocket, LLM structured-output and HITL schemas
  security.py           HMAC, log sanitiser, path guard, secret scanner
  ws_manager.py         EventHub: WebSocket + SSE fan-out with replay buffers
  catalog.py            stages, agent steps and scenarios shared with the dashboard
  routes/               health, webhooks, runs, simulate, stream (SSE + WS)
  services/             github, llm, validator, simulator, run_reporter (single write path)
  agent/                state, prompts, nodes, graph, runner
tests/                  61 tests, offline
demo_repo_template/     sample repo with three one-line failure triggers
```

## Pre-demo checks and offline fakes

- `python scripts/live_check.py [--repo you/demo] [--webhook-url https://.../api/webhooks/github]` verifies your token, repository permissions and workflow, a real structured Gemini diagnosis, and webhook signature handling. It writes nothing to GitHub.
- `python scripts/fake_live_server.py --port 8000` runs the backend with in-memory GitHub and LLM fakes. It is used by the browser tests to exercise the live GitHub path without keys. Do not use it for the real demo.

## Known limitations

- The dashboard's pause control only affects its client-side simulation. In Live mode the selected playback speed applies to the next injected run.
- Patch checks are static. Behavioural proof comes from the real CI re-run in the `verify` node, not from a sandbox inside the backend.
