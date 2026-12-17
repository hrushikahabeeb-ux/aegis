import { AnimatePresence, motion } from 'framer-motion'
import { ChevronDown, Filter, Terminal } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { PASSING_LOGS, STAGES, type LogLine } from '../data/scenarios'
import type { SimulationApi } from '../hooks/usePipelineSimulation'
import { cn } from '../lib/format'

const NOISE = [
  'DEBUG asyncio: Using selector: EpollSelector',
  '::group::Run actions/setup-python@v5',
  'Successfully set up CPython (3.12.4)',
  'cache restored from key: pip-Linux-3f9a1c…',
  'PASSED tests/api/test_health.py::test_ready',
  'PASSED tests/billing/test_invoice.py::test_rounding[EUR]',
  'PASSED tests/billing/test_invoice.py::test_rounding[JPY]',
  'WARNING  urllib3.connectionpool: Retrying (Retry(total=2))',
  '::endgroup::',
  '[coverage] src/api/router.py 98%',
]

const levelTone: Record<LogLine['level'], string> = {
  cmd: 'text-ink',
  info: 'text-ink-2',
  dim: 'text-ink-3',
  ok: 'text-emerald',
  warn: 'text-amber',
  error: 'text-red-300',
}

export function LogInspector({ sim }: { sim: SimulationApi }) {
  const { state, scenario } = sim
  const id = state.selectedStage
  const status = state.stages[id]
  const def = STAGES.find((s) => s.id === id)!
  const [raw, setRaw] = useState(false)
  const scroller = useRef<HTMLDivElement>(null)


  const passing = scenario.passingLogs ?? PASSING_LOGS
  const lines: LogLine[] = useMemo(() => {
    if (status === 'failed' || status === 'rolledback') return scenario.failLog
    if (status === 'healed' && id !== scenario.failingStage) return passing[id] ?? PASSING_LOGS[id]
    if (status === 'healed') return [...scenario.failLog.slice(-2).map((l) => ({ ...l, level: 'dim' as const })), { level: 'dim', text: '── re-run after PR merge ──' }, ...scenario.healedLog]
    if (status === 'passed') return passing[id] ?? PASSING_LOGS[id]
    if (status === 'running' || status === 'rerunning') return (passing[id] ?? PASSING_LOGS[id]).slice(0, 2)
    return []
  }, [status, scenario, id, passing])

  const showFold = (status === 'failed' || status === 'rolledback') && id === scenario.failingStage
  const hidden = scenario.rawLogLines - scenario.failLog.length

  useEffect(() => {
    const el = scroller.current
    if (el) el.scrollTop = raw ? 0 : el.scrollHeight
  }, [lines, raw])

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-2.5 border-b border-white/[0.06] px-4 py-3">
        <Terminal className="size-4 text-ink-2" />
        <span className="tracking-ui text-[13px] font-medium text-ink">{def.label}</span>
        <span className="font-mono text-[11px] text-ink-3">job: {def.job}</span>
        <span
          className={cn(
            'ml-auto rounded px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider',
            status === 'failed' && 'bg-crimson/12 text-crimson',
            (status === 'passed' || status === 'healed') && 'bg-emerald/12 text-emerald',
            (status === 'running' || status === 'rerunning') && 'bg-white/[0.06] text-ink-2',
            (status === 'idle' || status === 'halted' || status === 'rolledback') && 'bg-white/[0.04] text-ink-3',
          )}
        >
          {status}
        </span>
      </div>

      {showFold && (
        <div className="flex items-center gap-2 border-b border-white/[0.06] bg-white/[0.015] px-4 py-1.5 text-[11px]">
          <Filter className="size-3 text-amber" />
          <span className="text-ink-3">
            Agent filtered <span className="font-mono text-ink-2">{scenario.rawLogLines.toLocaleString()}</span> lines to{' '}
            <span className="font-mono text-ink-2">{scenario.failLog.length}</span> that matter
          </span>
          <button
            type="button"
            data-cursor={raw ? 'FOCUS' : 'RAW LOG'}
            onClick={() => setRaw((r) => !r)}
            className="ml-auto flex items-center gap-1 rounded px-1.5 py-0.5 text-ink-2 hover:bg-white/[0.05] hover:text-ink"
          >
            {raw ? 'Focused' : 'Raw'}
            <ChevronDown className={cn('size-3 transition-transform', raw && 'rotate-180')} />
          </button>
        </div>
      )}

      <div ref={scroller} data-cursor-native className="min-h-0 flex-1 overflow-auto py-2 font-mono text-[11.5px] leading-[1.65]">
        {lines.length === 0 ? (
          <div className="flex h-full items-center justify-center text-[11px] text-ink-3">
            {status === 'halted' ? 'Skipped: upstream stage failed' : 'Stage not executed in this run'}
          </div>
        ) : (
          <>
            <AnimatePresence initial={false}>
              {raw && showFold && (
                <motion.div
                  key="noise"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: 'auto', opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  className="overflow-hidden"
                >
                  {Array.from({ length: 36 }).map((_, i) => (
                    <div key={i} className="flex gap-3 px-4 text-ink-3/70">
                      <span className="w-10 shrink-0 select-none text-right text-ink-3/50">{i + 1}</span>
                      <span className="whitespace-pre">{NOISE[(i * 7) % NOISE.length]}</span>
                    </div>
                  ))}
                  <div className="px-4 py-1 text-center text-[10.5px] text-ink-3">⋯ {(hidden - 36).toLocaleString()} more lines ⋯</div>
                </motion.div>
              )}
            </AnimatePresence>
            {lines.map((l, i) => {
              const no = showFold ? hidden + i + 1 : i + 1
              return (
                <motion.div
                  key={`${state.runId}-${id}-${status}-${i}`}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: Math.min(i * 0.025, 0.4) }}
                  className={cn('flex gap-3 px-4', l.level === 'error' && 'bg-red-500/[0.07]')}
                >
                  <span className="w-10 shrink-0 select-none text-right text-ink-3/50">{no}</span>
                  <span className={cn('whitespace-pre', levelTone[l.level])}>{l.text || ' '}</span>
                </motion.div>
              )
            })}
            {(status === 'running' || status === 'rerunning') && (
              <div className="flex gap-3 px-4">
                <span className="w-10" />
                <span className="caret inline-block h-3 w-1.5 translate-y-[3px] bg-ink-2" />
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}
