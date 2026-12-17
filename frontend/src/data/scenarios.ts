/* ------------------------------------------------------------------
   Authentic failure scenarios used by the client-side simulation.
   Each one mirrors the payload the FastAPI + LangGraph backend will
   stream later: failing logs, tool calls, diagnosis, risk, and diff.
------------------------------------------------------------------- */

export type StageId = 'commit' | 'build' | 'test' | 'docker' | 'deploy'

export interface StageDef {
  id: StageId
  label: string
  sub: string
  job: string
  baseMs: number
}

export const STAGES: StageDef[] = [
  { id: 'commit', label: 'Commit', sub: 'a9f3c2', job: 'checkout', baseMs: 700 },
  { id: 'build', label: 'Build', sub: 'pip · wheel', job: 'build', baseMs: 1300 },
  { id: 'test', label: 'Unit Tests', sub: 'pytest · 214', job: 'test', baseMs: 1500 },
  { id: 'docker', label: 'Docker Build', sub: 'buildx · amd64', job: 'image', baseMs: 1400 },
  { id: 'deploy', label: 'Deploy', sub: 'k8s · prod-eu', job: 'deploy', baseMs: 1200 },
]

export type LogLevel = 'cmd' | 'info' | 'dim' | 'ok' | 'warn' | 'error'
export interface LogLine {
  level: LogLevel
  text: string
}

export type AgentLogKind = 'tool' | 'result' | 'think' | 'ok' | 'warn'
export interface AgentLog {
  kind: AgentLogKind
  text: string
}

export type AgentStepId = 'webhook' | 'parse' | 'diagnose' | 'patch' | 'approval' | 'merge' | 'verify'

export interface AgentStepDef {
  id: AgentStepId
  title: string
  detail: string
}

export const AGENT_STEPS: AgentStepDef[] = [
  { id: 'webhook', title: 'Webhook Received', detail: 'workflow_run.failed' },
  { id: 'parse', title: 'Log Parsing & Stack Trace Isolation', detail: 'observe' },
  { id: 'diagnose', title: 'Root Cause Diagnosis & Risk Scoring', detail: 'diagnose' },
  { id: 'patch', title: 'Generating Verified Patch', detail: 'patch' },
  { id: 'approval', title: 'Awaiting Human-in-the-Loop Approval', detail: 'gate' },
  { id: 'merge', title: 'Opening PR & Merging Fix', detail: 'act' },
  { id: 'verify', title: 'Closed-Loop Verification', detail: 'verify' },
]

export type DiffKind = 'hunk' | 'ctx' | 'del' | 'add'
export interface DiffLine {
  kind: DiffKind
  oldNo?: number
  newNo?: number
  text: string
}

export type RiskLevel = 'LOW' | 'MEDIUM' | 'HIGH'

export interface Guardrail {
  label: string
  value: string
  /** false renders a warning instead of a check (live validation results). */
  ok?: boolean
}

export interface Scenario {
  id: 'unit-test' | 'missing-dep' | 'dockerfile'
  index: number
  name: string
  short: string
  failingStage: StageId
  commit: { sha: string; message: string; author: string; filesChanged: number }
  exitCode: number
  rawLogLines: number
  failLog: LogLine[]
  healedLog: LogLine[]
  agentLogs: Record<Exclude<AgentStepId, 'approval'>, AgentLog[]>
  agentLatencyMs: Record<Exclude<AgentStepId, 'approval'>, number>
  diagnosis: {
    title: string
    summary: string
    rootCause: string
    evidence: { label: string; value: string }[]
  }
  confidence: number
  risk: {
    level: RiskLevel
    score: number // 0-100
    factors: { label: string; value: string }[]
  }
  patch: {
    file: string
    language: string
    additions: number
    deletions: number
    pr: number
    branch: string
    title: string
    diff: DiffLine[]
  }
  guardrails: Guardrail[]
  manualMttrMin: number
  /** Live overlay fields (set when the backend streams a real GitHub incident). */
  repo?: string
  branch?: string
  prUrl?: string
  workflowUrl?: string
  passingLogs?: Partial<Record<StageId, LogLine[]>>
}

const passing = {
  commit: [
    { level: 'cmd', text: '$ git fetch --depth=50 origin main' },
    { level: 'dim', text: 'From github.com:org/payment-gateway-api' },
    { level: 'info', text: 'HEAD is now at a9f3c2 (main)' },
    { level: 'ok', text: '✓ checkout complete · 0.6s' },
  ],
  build: [
    { level: 'cmd', text: '$ pip install -r requirements.txt --require-hashes' },
    { level: 'dim', text: 'Collecting fastapi==0.115.4 (from -r requirements.txt (line 3))' },
    { level: 'dim', text: 'Collecting pyjwt[crypto]==2.9.0' },
    { level: 'dim', text: 'Successfully installed 47 packages' },
    { level: 'cmd', text: '$ python -c "import app.main"' },
    { level: 'ok', text: '✓ build succeeded · 1.3s' },
  ],
  test: [
    { level: 'cmd', text: '$ pytest -q --maxfail=5 --cov=src' },
    { level: 'dim', text: 'collected 214 items' },
    { level: 'dim', text: 'tests/auth ........................................  [ 18%]' },
    { level: 'dim', text: 'tests/api .........................................  [ 61%]' },
    { level: 'dim', text: 'tests/billing ......................................  [100%]' },
    { level: 'ok', text: '✓ 214 passed in 11.82s · coverage 94%' },
  ],
  docker: [
    { level: 'cmd', text: '$ docker buildx build --platform linux/amd64 -t pgw-api:a9f3c2 .' },
    { level: 'dim', text: '#8 [builder 4/6] RUN uv sync --frozen --no-dev' },
    { level: 'dim', text: '#11 [runtime 3/4] COPY --from=builder /app/.venv /app/.venv' },
    { level: 'dim', text: '#13 exporting layers 2.1s done' },
    { level: 'ok', text: '✓ image pgw-api:a9f3c2 · 142MB' },
  ],
  deploy: [
    { level: 'cmd', text: '$ kubectl rollout status deploy/pgw-api -n prod-eu' },
    { level: 'dim', text: 'Waiting for 3 of 6 updated replicas to be available…' },
    { level: 'dim', text: 'readiness /healthz 200 · p99 41ms' },
    { level: 'ok', text: '✓ deployment "pgw-api" successfully rolled out' },
  ],
} satisfies Record<StageId, LogLine[]>

export const PASSING_LOGS: Record<StageId, LogLine[]> = passing

/* ---------------------------------------------------------------- */

const unitTest: Scenario = {
  id: 'unit-test',
  index: 1,
  name: 'Broken Unit Test',
  short: 'TypeError in token validator',
  failingStage: 'test',
  commit: {
    sha: 'a9f3c2',
    message: 'refactor(auth): migrate token expiry to tz-aware datetimes',
    author: 'priya.n',
    filesChanged: 3,
  },
  exitCode: 1,
  rawLogLines: 2147,
  failLog: [
    { level: 'cmd', text: '$ pytest -q --maxfail=5 --cov=src' },
    { level: 'dim', text: 'collected 214 items' },
    { level: 'dim', text: 'tests/auth ......F.F' },
    { level: 'dim', text: '' },
    { level: 'error', text: '___________ test_rejects_expired_token ___________' },
    { level: 'dim', text: '    def test_rejects_expired_token(expired_jwt):' },
    { level: 'dim', text: '        with pytest.raises(TokenExpiredError):' },
    { level: 'info', text: '>           validate_token(expired_jwt)' },
    { level: 'dim', text: '' },
    { level: 'dim', text: 'src/auth/token_validator.py:27: in validate_token' },
    { level: 'info', text: '    if expires_at < datetime.utcnow():' },
    { level: 'error', text: "E   TypeError: can't compare offset-naive and offset-aware datetimes" },
    { level: 'dim', text: '' },
    { level: 'error', text: 'FAILED tests/auth/test_token_validator.py::test_rejects_expired_token' },
    { level: 'error', text: 'FAILED tests/auth/test_token_validator.py::test_accepts_valid_token' },
    { level: 'warn', text: '2 failed, 212 passed in 12.04s' },
    { level: 'error', text: 'Error: Process completed with exit code 1.' },
  ],
  healedLog: [
    { level: 'cmd', text: '$ pytest -q --maxfail=5 --cov=src' },
    { level: 'dim', text: 'collected 214 items' },
    { level: 'dim', text: 'tests/auth ........................................  [ 18%]' },
    { level: 'ok', text: 'tests/auth/test_token_validator.py::test_rejects_expired_token PASSED' },
    { level: 'ok', text: 'tests/auth/test_token_validator.py::test_accepts_valid_token PASSED' },
    { level: 'ok', text: '✓ 214 passed in 11.71s · coverage 94%' },
  ],
  agentLogs: {
    webhook: [
      { kind: 'tool', text: 'POST /webhooks/github  event=workflow_run  action=completed' },
      { kind: 'result', text: 'conclusion=failure  run_id=4829  job=test  sha=a9f3c2' },
      { kind: 'ok', text: 'HMAC-SHA256 signature verified · graph state hydrated' },
    ],
    parse: [
      { kind: 'tool', text: 'github.get_job_logs(run_id=4829, job="test")' },
      { kind: 'result', text: '2,147 lines · 186 KB' },
      { kind: 'think', text: 'Stripping ANSI, collapsing 212 passing test lines…' },
      { kind: 'think', text: 'Isolated 2 failures with identical frame: token_validator.py:27' },
      { kind: 'tool', text: 'github.compare(base="7e1d04", head="a9f3c2")' },
      { kind: 'result', text: '3 files · src/auth/token_validator.py touched (+4 −3)' },
    ],
    diagnose: [
      { kind: 'tool', text: 'github.get_file("src/auth/token_validator.py", ref="a9f3c2")' },
      { kind: 'think', text: 'expires_at is built with tz=timezone.utc (aware).' },
      { kind: 'think', text: 'Comparison operand datetime.utcnow() returns a naive datetime.' },
      { kind: 'think', text: 'Commit a9f3c2 migrated one side of the comparison, not both.' },
      { kind: 'tool', text: 'code_graph.dependents("validate_token")' },
      { kind: 'result', text: '3 callers · auth middleware, webhook verifier, admin API' },
      { kind: 'ok', text: 'Risk score 18/100 · LOW · confidence 96%' },
    ],
    patch: [
      { kind: 'think', text: 'Minimal fix: make "now" tz-aware; keep public API unchanged.' },
      { kind: 'tool', text: 'sandbox.apply_patch(branch="aegis/fix-4829")' },
      { kind: 'tool', text: 'sandbox.run("pytest tests/auth -q")' },
      { kind: 'result', text: '41 passed in 2.31s' },
      { kind: 'tool', text: 'sandbox.run("pytest -q")' },
      { kind: 'ok', text: '214 passed · 0 regressions · patch verified' },
    ],
    merge: [
      { kind: 'tool', text: 'github.create_pull_request(head="aegis/fix-4829", base="main")' },
      { kind: 'result', text: 'PR #142 opened · approved by @you via HITL gate' },
      { kind: 'tool', text: 'github.merge_pull_request(142, method="squash")' },
      { kind: 'ok', text: 'merged as 5c07be1 · workflow re-dispatched' },
    ],
    verify: [
      { kind: 'tool', text: 'github.watch_workflow_run(run_id=4830)' },
      { kind: 'result', text: 'Unit Tests ✓ · Docker Build ✓ · Deploy ✓' },
      { kind: 'ok', text: 'Closed loop complete · incident auto-resolved' },
    ],
  },
  agentLatencyMs: { webhook: 800, parse: 1400, diagnose: 1900, patch: 2300, merge: 1300, verify: 1000 },
  diagnosis: {
    title: 'Naive vs. aware datetime comparison',
    summary:
      'Commit a9f3c2 made token expiry timezone-aware but left the comparison against datetime.utcnow(), which is naive. Python refuses to compare them, so every expiry check raises TypeError.',
    rootCause: 'src/auth/token_validator.py:27',
    evidence: [
      { label: 'Failing tests', value: '2 of 214' },
      { label: 'Introduced by', value: 'a9f3c2 · priya.n' },
      { label: 'Signal / noise', value: '6 of 2,147 lines' },
    ],
  },
  confidence: 96,
  risk: {
    level: 'LOW',
    score: 18,
    factors: [
      { label: 'Files touched', value: '1' },
      { label: 'Call sites', value: '3' },
      { label: 'Test coverage', value: '94%' },
      { label: 'Public API change', value: 'None' },
    ],
  },
  patch: {
    file: 'src/auth/token_validator.py',
    language: 'python',
    additions: 2,
    deletions: 2,
    pr: 142,
    branch: 'aegis/fix-4829',
    title: 'fix(auth): compare token expiry against tz-aware now()',
    diff: [
      { kind: 'hunk', text: '@@ -1,8 +1,8 @@' },
      { kind: 'ctx', oldNo: 1, newNo: 1, text: 'import jwt' },
      { kind: 'del', oldNo: 2, text: 'from datetime import datetime' },
      { kind: 'add', newNo: 2, text: 'from datetime import datetime, timezone' },
      { kind: 'ctx', oldNo: 3, newNo: 3, text: '' },
      { kind: 'ctx', oldNo: 4, newNo: 4, text: 'from app.config import settings' },
      { kind: 'ctx', oldNo: 5, newNo: 5, text: 'from .errors import TokenExpiredError' },
      { kind: 'hunk', text: '@@ -21,9 +21,9 @@ def validate_token(token: str) -> Claims:' },
      { kind: 'ctx', oldNo: 21, newNo: 21, text: '    payload = jwt.decode(' },
      { kind: 'ctx', oldNo: 22, newNo: 22, text: '        token, settings.JWT_PUBLIC_KEY, algorithms=["RS256"]' },
      { kind: 'ctx', oldNo: 23, newNo: 23, text: '    )' },
      { kind: 'ctx', oldNo: 24, newNo: 24, text: '    expires_at = datetime.fromtimestamp(' },
      { kind: 'ctx', oldNo: 25, newNo: 25, text: '        payload["exp"], tz=timezone.utc' },
      { kind: 'ctx', oldNo: 26, newNo: 26, text: '    )' },
      { kind: 'del', oldNo: 27, text: '    if expires_at < datetime.utcnow():' },
      { kind: 'add', newNo: 27, text: '    if expires_at < datetime.now(timezone.utc):' },
      { kind: 'ctx', oldNo: 28, newNo: 28, text: '        raise TokenExpiredError(payload["sub"])' },
      { kind: 'ctx', oldNo: 29, newNo: 29, text: '    return Claims.model_validate(payload)' },
    ],
  },
  guardrails: [
    { label: 'Sandbox tests', value: '214/214' },
    { label: 'Secrets scan', value: 'clean' },
    { label: 'Scope', value: '1 file' },
    { label: 'Target', value: 'PR → main' },
  ],
  manualMttrMin: 134,
}

const missingDep: Scenario = {
  id: 'missing-dep',
  index: 2,
  name: 'Missing Dependency',
  short: 'ModuleNotFoundError: orjson',
  failingStage: 'build',
  commit: {
    sha: 'a9f3c2',
    message: 'perf(api): switch response serializer to orjson',
    author: 'dmitri.k',
    filesChanged: 2,
  },
  exitCode: 1,
  rawLogLines: 1388,
  failLog: [
    { level: 'cmd', text: '$ pip install -r requirements.txt --require-hashes' },
    { level: 'dim', text: 'Successfully installed 47 packages' },
    { level: 'cmd', text: '$ python -c "import app.main"' },
    { level: 'dim', text: 'Traceback (most recent call last):' },
    { level: 'dim', text: '  File "<string>", line 1, in <module>' },
    { level: 'dim', text: '  File "/work/src/app/main.py", line 9, in <module>' },
    { level: 'dim', text: '    from app.api.router import api_router' },
    { level: 'dim', text: '  File "/work/src/app/api/serializers.py", line 4, in <module>' },
    { level: 'info', text: '    import orjson' },
    { level: 'error', text: "ModuleNotFoundError: No module named 'orjson'" },
    { level: 'error', text: 'Error: Process completed with exit code 1.' },
  ],
  healedLog: [
    { level: 'cmd', text: '$ pip install -r requirements.txt --require-hashes' },
    { level: 'dim', text: 'Collecting orjson==3.10.7 (from -r requirements.txt (line 14))' },
    { level: 'dim', text: 'Successfully installed 48 packages' },
    { level: 'cmd', text: '$ python -c "import app.main"' },
    { level: 'ok', text: '✓ build succeeded · 1.4s' },
  ],
  agentLogs: {
    webhook: [
      { kind: 'tool', text: 'POST /webhooks/github  event=workflow_run  action=completed' },
      { kind: 'result', text: 'conclusion=failure  run_id=4829  job=build  sha=a9f3c2' },
      { kind: 'ok', text: 'HMAC-SHA256 signature verified · graph state hydrated' },
    ],
    parse: [
      { kind: 'tool', text: 'github.get_job_logs(run_id=4829, job="build")' },
      { kind: 'result', text: '1,388 lines · 94 KB' },
      { kind: 'think', text: 'Last non-zero exit follows smoke import of app.main.' },
      { kind: 'think', text: "Terminal frame: ModuleNotFoundError: No module named 'orjson'" },
      { kind: 'tool', text: 'github.compare(base="7e1d04", head="a9f3c2")' },
      { kind: 'result', text: '2 files · serializers.py imports orjson · requirements.txt untouched' },
    ],
    diagnose: [
      { kind: 'tool', text: 'github.get_file("requirements.txt", ref="a9f3c2")' },
      { kind: 'think', text: 'orjson is imported at module load but never declared.' },
      { kind: 'think', text: 'Works locally because it is a transitive dev dependency of pytest-benchmark.' },
      { kind: 'tool', text: 'pypi.resolve("orjson", python="3.12", platform="manylinux")' },
      { kind: 'result', text: 'orjson 3.10.7 · MIT · 0 known CVEs (osv.dev)' },
      { kind: 'warn', text: 'New runtime dependency → supply-chain surface increases' },
      { kind: 'ok', text: 'Risk score 46/100 · MEDIUM · confidence 92%' },
    ],
    patch: [
      { kind: 'think', text: 'Pin exact version with hash to satisfy --require-hashes.' },
      { kind: 'tool', text: 'pip_compile.add("orjson==3.10.7", generate_hashes=True)' },
      { kind: 'tool', text: 'sandbox.run("pip install -r requirements.txt --require-hashes")' },
      { kind: 'result', text: 'Successfully installed 48 packages' },
      { kind: 'tool', text: 'sandbox.run("python -c \'import app.main\' && pytest -q")' },
      { kind: 'ok', text: '214 passed · import graph clean · patch verified' },
    ],
    merge: [
      { kind: 'tool', text: 'github.create_pull_request(head="aegis/fix-4829", base="main")' },
      { kind: 'result', text: 'PR #143 opened · approved by @you via HITL gate' },
      { kind: 'tool', text: 'github.merge_pull_request(143, method="squash")' },
      { kind: 'ok', text: 'merged as 0b9e7aa · workflow re-dispatched' },
    ],
    verify: [
      { kind: 'tool', text: 'github.watch_workflow_run(run_id=4830)' },
      { kind: 'result', text: 'Build ✓ · Unit Tests ✓ · Docker Build ✓ · Deploy ✓' },
      { kind: 'ok', text: 'Closed loop complete · incident auto-resolved' },
    ],
  },
  agentLatencyMs: { webhook: 700, parse: 1200, diagnose: 2100, patch: 2400, merge: 1300, verify: 1000 },
  diagnosis: {
    title: 'Undeclared runtime dependency',
    summary:
      'serializers.py now imports orjson at module load, but requirements.txt was not updated. It only worked locally because orjson arrives transitively through a dev-only package.',
    rootCause: 'requirements.txt (missing orjson)',
    evidence: [
      { label: 'Failing step', value: 'smoke import' },
      { label: 'Introduced by', value: 'a9f3c2 · dmitri.k' },
      { label: 'Signal / noise', value: '3 of 1,388 lines' },
    ],
  },
  confidence: 92,
  risk: {
    level: 'MEDIUM',
    score: 46,
    factors: [
      { label: 'Files touched', value: '1' },
      { label: 'New packages', value: '1 (MIT)' },
      { label: 'Known CVEs', value: '0' },
      { label: 'Image size', value: '+0.4 MB' },
    ],
  },
  patch: {
    file: 'requirements.txt',
    language: 'text',
    additions: 3,
    deletions: 0,
    pr: 143,
    branch: 'aegis/fix-4829',
    title: 'build(deps): declare orjson runtime dependency',
    diff: [
      { kind: 'hunk', text: '@@ -9,6 +9,9 @@ httpx==0.27.2 \\' },
      { kind: 'ctx', oldNo: 9, newNo: 9, text: 'httpx==0.27.2 \\' },
      { kind: 'ctx', oldNo: 10, newNo: 10, text: '    --hash=sha256:7bb2708e112d8fdd7829cd4243970f0c223274051cb35ee80c03301ee29a3df0' },
      { kind: 'ctx', oldNo: 11, newNo: 11, text: 'idna==3.10 \\' },
      { kind: 'ctx', oldNo: 12, newNo: 12, text: '    --hash=sha256:946d195a0d259cbba61165e88e65941f16e9b36ea6ddb97f00452bae8b1287d3' },
      { kind: 'add', newNo: 13, text: '# via app.api.serializers (added by AegisCI, run #4829)' },
      { kind: 'add', newNo: 14, text: 'orjson==3.10.7 \\' },
      { kind: 'add', newNo: 15, text: '    --hash=sha256:44a96f2d4c3af51bfac6bc4ef7b182aa33f2f054fd7f914cc9ffbb2df6c1ec4e' },
      { kind: 'ctx', oldNo: 13, newNo: 16, text: 'pydantic==2.9.2 \\' },
      { kind: 'ctx', oldNo: 14, newNo: 17, text: '    --hash=sha256:f048cec7b26778210e28a0459867920654d48e5e62db0958433636cde4254f12' },
    ],
  },
  guardrails: [
    { label: 'License', value: 'MIT' },
    { label: 'CVE scan', value: '0 found' },
    { label: 'Hash-pinned', value: 'yes' },
    { label: 'Target', value: 'PR → main' },
  ],
  manualMttrMin: 52,
}

const dockerfile: Scenario = {
  id: 'dockerfile',
  index: 3,
  name: 'Dockerfile Misconfig',
  short: 'COPY --from path not found',
  failingStage: 'docker',
  commit: {
    sha: 'a9f3c2',
    message: 'chore(docker): move builder workdir to /srv/app',
    author: 'sam.o',
    filesChanged: 1,
  },
  exitCode: 1,
  rawLogLines: 912,
  failLog: [
    { level: 'cmd', text: '$ docker buildx build --platform linux/amd64 -t pgw-api:a9f3c2 .' },
    { level: 'dim', text: '#5 [builder 2/6] WORKDIR /srv/app' },
    { level: 'dim', text: '#8 [builder 4/6] RUN uv sync --frozen --no-dev' },
    { level: 'dim', text: '#8 DONE 6.4s' },
    { level: 'info', text: '#11 [runtime 3/4] COPY --from=builder /app/.venv /app/.venv' },
    { level: 'error', text: '#11 ERROR: failed to calculate checksum of ref 1f7c…: "/app/.venv": not found' },
    { level: 'dim', text: '------' },
    { level: 'dim', text: ' > [runtime 3/4] COPY --from=builder /app/.venv /app/.venv:' },
    { level: 'dim', text: '------' },
    { level: 'info', text: 'Dockerfile:22' },
    { level: 'error', text: 'ERROR: failed to solve: failed to compute cache key: "/app/.venv": not found' },
    { level: 'error', text: 'Error: buildx failed with: exit code 1' },
  ],
  healedLog: [
    { level: 'cmd', text: '$ docker buildx build --platform linux/amd64 -t pgw-api:5c07be1 .' },
    { level: 'dim', text: '#11 [runtime 3/4] COPY --from=builder /srv/app/.venv /app/.venv' },
    { level: 'dim', text: '#11 DONE 0.9s' },
    { level: 'dim', text: '#13 exporting layers 2.0s done' },
    { level: 'ok', text: '✓ image pgw-api:5c07be1 · 142MB · smoke /healthz 200' },
  ],
  agentLogs: {
    webhook: [
      { kind: 'tool', text: 'POST /webhooks/github  event=workflow_run  action=completed' },
      { kind: 'result', text: 'conclusion=failure  run_id=4829  job=image  sha=a9f3c2' },
      { kind: 'ok', text: 'HMAC-SHA256 signature verified · graph state hydrated' },
    ],
    parse: [
      { kind: 'tool', text: 'github.get_job_logs(run_id=4829, job="image")' },
      { kind: 'result', text: '912 lines · 61 KB' },
      { kind: 'think', text: 'BuildKit step #11 failed computing cache key for COPY --from=builder.' },
      { kind: 'think', text: 'Source path "/app/.venv" does not exist in the builder stage.' },
      { kind: 'tool', text: 'github.compare(base="7e1d04", head="a9f3c2")' },
      { kind: 'result', text: 'Dockerfile · WORKDIR /app → /srv/app in builder stage only' },
    ],
    diagnose: [
      { kind: 'tool', text: 'dockerfile.parse("Dockerfile")' },
      { kind: 'think', text: 'builder writes .venv to $WORKDIR → /srv/app/.venv' },
      { kind: 'think', text: 'runtime stage still copies from the old path /app/.venv' },
      { kind: 'tool', text: 'registry.consumers("pgw-api")' },
      { kind: 'result', text: '4 services pull this base image · prod-eu, prod-us' },
      { kind: 'warn', text: 'Container change reaches production on 2 regions → wide blast radius' },
      { kind: 'ok', text: 'Risk score 71/100 · HIGH · confidence 89%' },
    ],
    patch: [
      { kind: 'think', text: 'Fix the COPY source; keep runtime WORKDIR /app to avoid touching k8s probes.' },
      { kind: 'tool', text: 'sandbox.apply_patch(branch="aegis/fix-4829")' },
      { kind: 'tool', text: 'sandbox.run("docker buildx build --load -t pgw-api:verify .")' },
      { kind: 'result', text: 'image built · 142MB (Δ 0 B)' },
      { kind: 'tool', text: 'sandbox.run("docker run --rm pgw-api:verify python -c \'import app.main\'")' },
      { kind: 'ok', text: 'container boots · /healthz 200 · patch verified' },
    ],
    merge: [
      { kind: 'tool', text: 'github.create_pull_request(head="aegis/fix-4829", base="main")' },
      { kind: 'result', text: 'PR #144 opened · approved by @you via HITL gate' },
      { kind: 'tool', text: 'github.merge_pull_request(144, method="squash")' },
      { kind: 'ok', text: 'merged as 5c07be1 · workflow re-dispatched' },
    ],
    verify: [
      { kind: 'tool', text: 'github.watch_workflow_run(run_id=4830)' },
      { kind: 'result', text: 'Docker Build ✓ · Deploy ✓ · canary 5% → 100%' },
      { kind: 'ok', text: 'Closed loop complete · incident auto-resolved' },
    ],
  },
  agentLatencyMs: { webhook: 800, parse: 1300, diagnose: 2000, patch: 2600, merge: 1300, verify: 1100 },
  diagnosis: {
    title: 'Stale COPY path after WORKDIR change',
    summary:
      'The builder stage now installs the virtualenv under /srv/app, but the runtime stage still copies /app/.venv. BuildKit cannot find the source path, so the image never builds.',
    rootCause: 'Dockerfile:22',
    evidence: [
      { label: 'Failing step', value: 'BuildKit #11' },
      { label: 'Introduced by', value: 'a9f3c2 · sam.o' },
      { label: 'Signal / noise', value: '4 of 912 lines' },
    ],
  },
  confidence: 89,
  risk: {
    level: 'HIGH',
    score: 71,
    factors: [
      { label: 'Files touched', value: '1' },
      { label: 'Image consumers', value: '4 services' },
      { label: 'Regions', value: 'eu + us' },
      { label: 'Rollout', value: 'canary 5%' },
    ],
  },
  patch: {
    file: 'Dockerfile',
    language: 'dockerfile',
    additions: 1,
    deletions: 1,
    pr: 144,
    branch: 'aegis/fix-4829',
    title: 'fix(docker): copy venv from builder WORKDIR',
    diff: [
      { kind: 'hunk', text: '@@ -15,10 +15,10 @@ RUN uv sync --frozen --no-dev' },
      { kind: 'ctx', oldNo: 15, newNo: 15, text: 'RUN uv sync --frozen --no-dev' },
      { kind: 'ctx', oldNo: 16, newNo: 16, text: '' },
      { kind: 'ctx', oldNo: 17, newNo: 17, text: 'FROM python:3.12-slim AS runtime' },
      { kind: 'ctx', oldNo: 18, newNo: 18, text: 'ENV PYTHONUNBUFFERED=1 \\' },
      { kind: 'ctx', oldNo: 19, newNo: 19, text: '    PATH="/app/.venv/bin:$PATH"' },
      { kind: 'ctx', oldNo: 20, newNo: 20, text: 'WORKDIR /app' },
      { kind: 'ctx', oldNo: 21, newNo: 21, text: 'RUN useradd --uid 10001 --no-create-home app' },
      { kind: 'del', oldNo: 22, text: 'COPY --from=builder /app/.venv /app/.venv' },
      { kind: 'add', newNo: 22, text: 'COPY --from=builder /srv/app/.venv /app/.venv' },
      { kind: 'ctx', oldNo: 23, newNo: 23, text: 'COPY --chown=app:app src/ ./src/' },
      { kind: 'ctx', oldNo: 24, newNo: 24, text: 'USER app' },
    ],
  },
  guardrails: [
    { label: 'Image boots', value: '/healthz 200' },
    { label: 'Size delta', value: '0 B' },
    { label: 'Rollout', value: 'canary' },
    { label: 'Target', value: 'PR → main' },
  ],
  manualMttrMin: 78,
}

export const SCENARIOS: Scenario[] = [unitTest, missingDep, dockerfile]

export const getScenario = (id: Scenario['id']) => SCENARIOS.find((s) => s.id === id)!
