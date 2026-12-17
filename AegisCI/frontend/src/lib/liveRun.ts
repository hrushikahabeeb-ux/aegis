/* ------------------------------------------------------------------
   Live-run detail stream.

   Besides the reducer actions (start, stage, phase, step, ...), the
   backend streams the real facts of the incident: repository, commit,
   agent log text, CI log lines, diagnosis, risk, diff, validation
   checks and PR. This module folds them into one LiveDetail object and
   overlays it onto the matching built-in Scenario, so every existing
   panel renders the real incident without knowing where data came from.

   Simulated backend runs keep the scripted scenario content and only
   take the backend's run id; GitHub runs take everything.
------------------------------------------------------------------- */

import { PASSING_LOGS, STAGES, type AgentLog, type AgentStepId, type DiffLine, type Guardrail, type LogLine, type RiskLevel, type Scenario, type StageId } from '../data/scenarios'

export type LiveSource = 'simulation' | 'github'

export interface LiveCheck {
  name: string
  ok: boolean
  severity: 'error' | 'warning' | 'info'
  detail: string
}

export interface LiveDetail {
  runId: number | null
  source: LiveSource | null
  repo: string | null
  branch: string | null
  workflowUrl: string | null
  commit: { sha: string; message: string; author: string } | null
  agentLogs: Partial<Record<AgentStepId, AgentLog[]>>
  logs: Partial<Record<StageId, { original?: LogLine[]; verify?: LogLine[]; total?: number }>>
  diagnosis: {
    title: string
    summary: string
    root_cause: string
    evidence: { label: string; value: string }[]
    confidence: number
  } | null
  risk: { level: RiskLevel; score: number; factors: { label: string; value: string }[] } | null
  patch: {
    file: string
    language: string
    title: string
    additions: number
    deletions: number
    lines: DiffLine[]
    branch?: string | null
  } | null
  checks: LiveCheck[]
  pr: { number: number; url: string | null; mergeSha?: string; branch?: string } | null
}

export type DetailAction =
  | { type: 'run'; runId: number; source: LiveSource; repo: string | null; branch: string | null; workflowUrl?: string | null; commit: { sha: string; message: string; author: string } }
  | { type: 'agentLog'; id: AgentStepId; kind: AgentLog['kind']; text: string }
  | { type: 'logs'; stage: StageId; phase: 'original' | 'verify'; lines: LogLine[]; total?: number | null }
  | { type: 'diagnosis'; diagnosis: NonNullable<LiveDetail['diagnosis']>; risk: NonNullable<LiveDetail['risk']> }
  | { type: 'patch'; patch: NonNullable<LiveDetail['patch']>; checks: LiveCheck[] }
  | { type: 'pr'; number: number; url: string | null; mergeSha?: string; branch?: string }
  | { type: 'start' }
  | { type: 'reset' }

export const DETAIL_TYPES = new Set(['run', 'agentLog', 'logs', 'diagnosis', 'patch', 'pr'])

export const emptyDetail = (): LiveDetail => ({
  runId: null,
  source: null,
  repo: null,
  branch: null,
  workflowUrl: null,
  commit: null,
  agentLogs: {},
  logs: {},
  diagnosis: null,
  risk: null,
  patch: null,
  checks: [],
  pr: null,
})

const LOG_KINDS = new Set(['tool', 'result', 'think', 'ok', 'warn'])
const LOG_LEVELS = new Set(['cmd', 'info', 'dim', 'ok', 'warn', 'error'])

export function detailReducer(d: LiveDetail, a: DetailAction): LiveDetail {
  switch (a.type) {
    case 'start':
    case 'reset':
      return emptyDetail()
    case 'run':
      return {
        ...emptyDetail(),
        runId: a.runId,
        source: a.source,
        repo: a.repo,
        branch: a.branch,
        workflowUrl: a.workflowUrl ?? null,
        commit: a.commit,
      }
    case 'agentLog': {
      const kind = (LOG_KINDS.has(a.kind) ? a.kind : 'result') as AgentLog['kind']
      return { ...d, agentLogs: { ...d.agentLogs, [a.id]: [...(d.agentLogs[a.id] ?? []), { kind, text: a.text }] } }
    }
    case 'logs': {
      const lines = a.lines.map((l) => ({ level: (LOG_LEVELS.has(l.level) ? l.level : 'info') as LogLine['level'], text: l.text }))
      const prev = d.logs[a.stage] ?? {}
      const next = { ...prev, [a.phase]: [...(prev[a.phase] ?? []), ...lines], ...(a.total != null ? { total: a.total } : {}) }
      return { ...d, logs: { ...d.logs, [a.stage]: next } }
    }
    case 'diagnosis':
      return { ...d, diagnosis: a.diagnosis, risk: a.risk }
    case 'patch':
      return { ...d, patch: a.patch, checks: a.checks }
    case 'pr':
      return {
        ...d,
        pr: {
          number: a.number,
          url: a.url ?? d.pr?.url ?? null,
          mergeSha: a.mergeSha ?? d.pr?.mergeSha,
          branch: a.branch ?? d.pr?.branch,
        },
      }
  }
}

const CHECK_LABELS: Record<string, string> = {
  path_guard: 'Path guard',
  size_limit: 'Size',
  surgical_scope: 'Scope',
  python_syntax: 'Python syntax',
  yaml_syntax: 'YAML',
  workflow_schema: 'Workflow',
  json_syntax: 'JSON',
  toml_syntax: 'TOML',
  dockerfile_syntax: 'Dockerfile',
  dockerfile_stages: 'Stages',
  dockerfile_copy_paths: 'COPY paths',
  requirements_syntax: 'Requirements',
  secrets_scan: 'Secrets scan',
  syntax: 'Syntax',
}

function guardrailsFrom(checks: LiveCheck[]): Guardrail[] {
  return checks
    .filter((c) => c.severity !== 'info')
    .map((c) => ({
      label: CHECK_LABELS[c.name] ?? c.name,
      value: c.ok ? (c.name === 'secrets_scan' ? 'clean' : 'pass') : c.severity === 'warning' ? 'warn' : 'fail',
      ok: c.ok,
    }))
}

const genericPassing = (): Partial<Record<StageId, LogLine[]>> =>
  Object.fromEntries(
    STAGES.map((s) => [s.id, [{ level: 'dim', text: `job: ${s.label}` }, { level: 'ok', text: '✓ completed successfully' }]]),
  ) as Partial<Record<StageId, LogLine[]>>

/** Overlay the live incident onto the scenario the dashboard is rendering. */
export function overlayScenario(sc: Scenario, d: LiveDetail): Scenario {
  if (d.source !== 'github') return sc
  const failing = d.logs[sc.failingStage]
  const failLog = failing?.original?.length ? failing.original : sc.failLog
  const out: Scenario = {
    ...sc,
    repo: d.repo ?? sc.repo,
    branch: d.branch ?? sc.branch,
    passingLogs: { ...PASSING_LOGS, ...genericPassing() },
    commit: d.commit
      ? { sha: d.commit.sha || sc.commit.sha, message: d.commit.message || sc.commit.message, author: d.commit.author || 'unknown', filesChanged: 0 }
      : sc.commit,
    failLog,
    rawLogLines: failing?.total ?? failLog.length,
    healedLog: failing?.verify?.length ? failing.verify : [{ level: 'ok', text: '✓ re-run passed after merge' }],
    agentLogs: {
      webhook: d.agentLogs.webhook ?? [],
      parse: d.agentLogs.parse ?? [],
      diagnose: d.agentLogs.diagnose ?? [],
      patch: d.agentLogs.patch ?? [],
      merge: d.agentLogs.merge ?? [],
      verify: d.agentLogs.verify ?? [],
    },
    prUrl: d.pr?.url ?? undefined,
    workflowUrl: d.workflowUrl ?? undefined,
    guardrails: d.checks.length ? guardrailsFrom(d.checks) : [],
  }
  if (d.diagnosis) {
    out.diagnosis = {
      title: d.diagnosis.title,
      summary: d.diagnosis.summary,
      rootCause: d.diagnosis.root_cause,
      evidence: d.diagnosis.evidence,
    }
    out.confidence = d.diagnosis.confidence
  }
  if (d.risk) out.risk = { level: d.risk.level, score: d.risk.score, factors: d.risk.factors }
  out.patch = {
    ...sc.patch,
    pr: d.pr?.number ?? 0,
    ...(d.patch
      ? {
          file: d.patch.file,
          language: d.patch.language,
          title: d.patch.title,
          additions: d.patch.additions,
          deletions: d.patch.deletions,
          branch: d.pr?.branch ?? d.patch.branch ?? sc.patch.branch,
          diff: d.patch.lines,
        }
      : {}),
  }
  return out
}

/** "PR #142", or "new PR" while the pull request has not been opened yet. */
export const prLabel = (sc: Scenario) => (sc.patch.pr > 0 ? `PR #${sc.patch.pr}` : 'new PR')
