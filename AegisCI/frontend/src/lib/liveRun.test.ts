import { describe, expect, it } from 'vitest'
import { getScenario } from '../data/scenarios'
import { detailReducer, emptyDetail, overlayScenario, prLabel, type DetailAction, type LiveDetail } from './liveRun'

const fold = (actions: DetailAction[]): LiveDetail => actions.reduce(detailReducer, emptyDetail())

const githubRun: DetailAction = {
  type: 'run',
  runId: 4831,
  source: 'github',
  repo: 'acme/demo',
  branch: 'main',
  workflowUrl: 'https://github.com/acme/demo/actions/runs/42',
  commit: { sha: 'abc1234', message: 'feat: arithmetic', author: 'dev' },
}

describe('detailReducer', () => {
  it('starts a fresh incident on run and clears on start/reset', () => {
    const d = fold([githubRun, { type: 'agentLog', id: 'parse', kind: 'tool', text: 'github.get_job_logs()' }])
    expect(d.runId).toBe(4831)
    expect(d.agentLogs.parse).toHaveLength(1)
    expect(detailReducer(d, { type: 'start' })).toEqual(emptyDetail())
    expect(detailReducer(d, { type: 'reset' }).runId).toBeNull()
  })

  it('appends logs per stage and phase, keeping the raw total', () => {
    const d = fold([
      githubRun,
      { type: 'logs', stage: 'test', phase: 'original', lines: [{ level: 'error', text: 'E assert -1 == 5' }], total: 2147 },
      { type: 'logs', stage: 'test', phase: 'verify', lines: [{ level: 'ok', text: '✓ Unit Tests · success' }] },
    ])
    expect(d.logs.test?.original?.[0].text).toBe('E assert -1 == 5')
    expect(d.logs.test?.verify).toHaveLength(1)
    expect(d.logs.test?.total).toBe(2147)
  })

  it('coerces unknown log kinds and levels to safe values', () => {
    const d = fold([
      githubRun,
      { type: 'agentLog', id: 'diagnose', kind: 'bogus' as never, text: 'x' },
      { type: 'logs', stage: 'build', phase: 'original', lines: [{ level: 'loud' as never, text: 'y' }] },
    ])
    expect(d.agentLogs.diagnose?.[0].kind).toBe('result')
    expect(d.logs.build?.original?.[0].level).toBe('info')
  })

  it('keeps PR url when the merge event arrives', () => {
    const d = fold([
      githubRun,
      { type: 'pr', number: 7, url: 'https://github.com/acme/demo/pull/7', branch: 'aegis-fix/run-4831' },
      { type: 'pr', number: 7, url: null, mergeSha: 'deadbeef' },
    ])
    expect(d.pr).toEqual({ number: 7, url: 'https://github.com/acme/demo/pull/7', branch: 'aegis-fix/run-4831', mergeSha: 'deadbeef' })
  })
})

describe('overlayScenario', () => {
  const base = getScenario('unit-test')

  it('leaves simulated backend runs on the scripted scenario', () => {
    const d = fold([{ ...githubRun, source: 'simulation' }])
    expect(overlayScenario(base, d)).toBe(base)
  })

  it('renders a GitHub incident with real data only', () => {
    const d = fold([
      githubRun,
      { type: 'agentLog', id: 'diagnose', kind: 'think', text: 'test_add fails because add() returns a - b.' },
      { type: 'logs', stage: 'test', phase: 'original', lines: [{ level: 'error', text: 'FAILED test_app.py::test_add' }], total: 120 },
      {
        type: 'diagnosis',
        diagnosis: { title: 'add() subtracts', summary: 'Uses a - b.', root_cause: 'app.py:2', evidence: [{ label: 'Failing test', value: 'test_add' }], confidence: 93 },
        risk: { level: 'LOW', score: 12, factors: [{ label: 'Files touched', value: '1' }] },
      },
      {
        type: 'patch',
        patch: { file: 'app.py', language: 'python', title: 'fix(app): add operands', additions: 1, deletions: 1, branch: 'aegis-fix/run-4831', lines: [{ kind: 'del', oldNo: 2, text: '    return a - b' }, { kind: 'add', newNo: 2, text: '    return a + b' }] },
        checks: [
          { name: 'python_syntax', ok: true, severity: 'error', detail: 'ok' },
          { name: 'dockerfile_copy_paths', ok: false, severity: 'warning', detail: 'outside WORKDIR' },
          { name: 'syntax', ok: true, severity: 'info', detail: 'skipped' },
        ],
      },
    ])
    const sc = overlayScenario(base, d)
    expect(sc.repo).toBe('acme/demo')
    expect(sc.commit.sha).toBe('abc1234')
    expect(sc.diagnosis.title).toBe('add() subtracts')
    expect(sc.diagnosis.rootCause).toBe('app.py:2')
    expect(sc.confidence).toBe(93)
    expect(sc.risk.score).toBe(12)
    expect(sc.patch.file).toBe('app.py')
    expect(sc.patch.diff).toHaveLength(2)
    expect(sc.patch.pr).toBe(0)
    expect(prLabel(sc)).toBe('new PR')
    expect(sc.failLog[0].text).toBe('FAILED test_app.py::test_add')
    expect(sc.rawLogLines).toBe(120)
    expect(sc.agentLogs.diagnose[0].text).toContain('a - b')
    expect(sc.agentLogs.webhook).toEqual([]) // never shows scripted text for a real incident
    expect(sc.guardrails).toEqual([
      { label: 'Python syntax', value: 'pass', ok: true },
      { label: 'COPY paths', value: 'warn', ok: false },
    ])
    expect(sc.passingLogs?.build?.[1].text).toContain('completed successfully')
  })

  it('switches to the real PR once it is opened', () => {
    const d = fold([githubRun, { type: 'pr', number: 12, url: 'https://github.com/acme/demo/pull/12' }])
    const sc = overlayScenario(base, d)
    expect(prLabel(sc)).toBe('PR #12')
    expect(sc.prUrl).toBe('https://github.com/acme/demo/pull/12')
  })
})
