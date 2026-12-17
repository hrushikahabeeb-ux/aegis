# AegisCI · Self-healing pipeline dashboard (PS-3)

Frontend for AegisCI: a live DAG of the CI pipeline, the LangGraph agent's reasoning stream, the
root-cause diagnosis, the patch diff, and a hold-to-approve human-in-the-loop gate.

## Run

```bash
npm install
npm run dev        # http://localhost:5173
npm run build      # type-check + production build into dist/
```

## Demo script (works offline, no backend needed)

1. Pick a scenario in the top-right dropdown (or press `1`, `2`, `3`).
2. Click **Inject Failure**. The pipeline runs, the failing stage shakes and turns crimson, and the agent node appears under it.
3. Watch **Agent Brain** stream tool calls (`github.get_job_logs`, `sandbox.run`, …), then the diagnosis card and diff appear.
4. Press and hold **Hold to Merge & Deploy** for 1.2 s (mouse, or focus it and hold Space/Enter).
5. The PR chip branches out in emerald, the failed stage re-runs, and Deploy turns green. The status bar shows MTTR next to the manual median.
6. Or press **Reject** to show the rollback path. `R` resets. `⌘K` / `Ctrl+K` opens the command palette.

### Presenting tips

- **Stage mode** (`S`, or the screen icon in the top bar): brightens muted text and borders and scales the UI to fit the screen (up to 1.35× on a 1080p projector).
- **Pace the agent**: `Space` pauses/resumes, and the footer has 0.5× / 1× / 2× playback speed so you can narrate each reasoning step.
- The diff scrolls itself to the **root-cause fix** line and tags it.
- After a heal, the graph shows **Recovered in mm:ss** next to the manual median, and Deploy shows the new version.

| # | Scenario | Fails at | Risk |
|---|----------|----------|------|
| 1 | Broken unit test (naive vs aware datetime) | Unit Tests | LOW |
| 2 | Missing dependency (`orjson` not in requirements) | Build | MEDIUM |
| 3 | Dockerfile misconfig (stale `COPY --from` path) | Docker Build | HIGH |

## Structure

```
src/
  data/scenarios.ts               3 scenarios: logs, tool calls, diagnosis, risk, diffs
  hooks/usePipelineSimulation.ts  client-side state machine (swap for SSE later)
  components/
    fx/InteractiveDotGrid.tsx     canvas crosshair grid, rAF only while moving
    fx/SpotlightCard.tsx          one shared pointer listener → CSS vars on every card
    fx/MagneticButton.tsx         spring pull, capped at 10px
    fx/TiltCard.tsx               ±6° tilt + inverse glare
    fx/ContextCursor.tsx          8px reticle → mono pill on [data-cursor]
    PipelineGraph.tsx             SVG + motion DAG, beams, agent node, healed branch
    AgentTimeline.tsx             streaming agent state machine
    DiagnosisCard.tsx, DiffViewer.tsx (risk meter, guardrails, HITL gate)
    LogInspector.tsx              per-stage logs, "2,147 → 17 lines" focus/raw toggle
    CommandPalette.tsx, TopBar.tsx, StatusBar.tsx, Toaster.tsx
```

No pointer coordinates are stored in React state: cursor effects use motion values or CSS
custom properties written directly to the DOM. `prefers-reduced-motion` is respected.

## Live backend (Simulated / Live switch)

The **Live** switch in the top bar connects to the FastAPI service in `../backend`. Set its URL in `.env.local` (`make setup` at the project root creates it):

```
VITE_AEGIS_API_URL=http://localhost:8000
```

If the backend is unreachable, the UI shows a toast and falls back to simulation, so the demo never breaks.

In Live mode the backend streams two kinds of actions over SSE (`/api/events`):

- **Reducer actions** (`start`, `stage`, `phase`, `step`, `patchReady`, `reset`). These drive `usePipelineSimulation` exactly as the client-side simulation does.
- **Detail actions** (`run`, `agentLog`, `logs`, `diagnosis`, `patch`, `pr`). These are folded by `src/lib/liveRun.ts` and overlaid onto the active scenario. For a real GitHub incident every panel then shows the real repository, commit, CI log, agent reasoning, diagnosis, risk, diff, validation results and PR. Simulated backend runs keep the scripted scenario content.

`src/lib/liveBackend.ts` holds the client: `POST /api/simulate` (Inject), `POST /api/runs/{id}/approval` (Hold to Merge / Reject, with the backend's run id) and `POST /api/simulate/reset` (Reset).

## Tests

```bash
npm test          # Vitest: live overlay reducer
npm run build     # type-check + production build
npm run lint
```

Browser end-to-end tests for the whole system live in `../e2e`.
