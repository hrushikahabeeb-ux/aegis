import { AnimatePresence, motion } from 'framer-motion'
import { Check, Minus } from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'
import { AGENT_STEPS, type AgentLog, type AgentStepId } from '../data/scenarios'
import type { SimulationApi } from '../hooks/usePipelineSimulation'
import { cn, fmtSecs } from '../lib/format'
import { prLabel } from '../lib/liveRun'
import { SPRING } from '../lib/motion'

function LogRow({ log, last }: { log: AgentLog; last: boolean }) {
  const prefix = { tool: '→', result: '←', think: '·', ok: '✓', warn: '!' }[log.kind]
  const tone = {
    tool: 'text-ink',
    result: 'text-ink-3',
    think: 'text-ink-2',
    ok: 'text-emerald',
    warn: 'text-amber',
  }[log.kind]

  let body: ReactNode = log.text
  if (log.kind === 'tool') {
    const m = log.text.match(/^([\w.]+)(\(.*\))$/)
    if (m)
      body = (
        <>
          <span className="text-amber/90">{m[1]}</span>
          <span className="text-ink-2">{m[2]}</span>
        </>
      )
  }

  return (
    <motion.div
      initial={{ opacity: 0, x: -4 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ duration: 0.22, ease: 'easeOut' }}
      className={cn('flex gap-2 font-mono text-[11px] leading-[1.6]', tone)}
    >
      <span className="w-2.5 shrink-0 select-none text-ink-3">{prefix}</span>
      <span className="min-w-0 break-words">
        {body}
        {last && <span className="caret ml-0.5 inline-block h-[11px] w-[6px] translate-y-[1px] bg-amber/80" />}
      </span>
    </motion.div>
  )
}

function StepRow({ id, index, sim }: { id: AgentStepId; index: number; sim: SimulationApi }) {
  const def = AGENT_STEPS[index]
  const st = sim.state.steps[id]
  const logs = id === 'approval' ? [] : sim.scenario.agentLogs[id]
  const shown = logs.slice(0, st.revealed)
  const active = st.status === 'active'
  const done = st.status === 'done'
  const skipped = st.status === 'skipped'
  const scroller = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const el = scroller.current
    if (el) el.scrollTop = el.scrollHeight
  }, [st.revealed])

  const subtitle =
    id === 'webhook'
      ? 'workflow_run.failed'
      : id === 'approval'
        ? `${prLabel(sim.scenario)} · ${sim.scenario.risk.level} risk`
        : def.detail

  return (
    <motion.li
      layout
      transition={SPRING}
      className={cn(
        'relative overflow-hidden rounded-lg border',
        active
          ? id === 'approval'
            ? 'border-amber/40 bg-amber/[0.06]'
            : 'border-amber/25 bg-[#141210]'
          : 'border-transparent',
      )}
    >
      {active && id !== 'approval' && <div className="scan-shimmer" />}
      <motion.div layout="position" className="flex items-center gap-3 px-3 py-2">
        <span className="relative grid size-5 shrink-0 place-items-center">
          {done ? (
            <motion.span
              initial={{ scale: 0.4, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              transition={SPRING}
              className="grid size-[18px] place-items-center rounded-full bg-emerald/12 text-emerald"
            >
              <Check className="size-3" strokeWidth={3} />
            </motion.span>
          ) : active ? (
            id === 'approval' ? (
              <span className="pulse-dot block size-2 rounded-full bg-amber text-amber" />
            ) : (
              <span className="block size-3.5 animate-spin rounded-full border-[1.5px] border-amber border-t-transparent" />
            )
          ) : skipped ? (
            <Minus className="size-3.5 text-ink-3" />
          ) : (
            <span className="font-mono text-[10px] text-ink-3">{String(index + 1).padStart(2, '0')}</span>
          )}
        </span>
        <span className="min-w-0 flex-1">
          <span
            className={cn(
              'tracking-ui block truncate text-[13px]',
              active ? 'font-medium text-ink' : done ? 'text-ink-2' : 'text-ink-3',
              skipped && 'line-through decoration-ink-3/60',
            )}
          >
            {def.title}
          </span>
          {active && (
            <motion.span
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className={cn('block font-mono text-[10.5px]', id === 'approval' ? 'text-amber' : 'text-ink-3')}
            >
              {subtitle}
            </motion.span>
          )}
        </span>
        {done && st.latencyMs != null && (
          <span className="font-mono text-[11px] tabular-nums text-emerald/90">{fmtSecs(st.latencyMs)}</span>
        )}
      </motion.div>
      <AnimatePresence initial={false}>
        {active && shown.length > 0 && (
          <motion.div
            key="logs"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={SPRING}
          >
            <div ref={scroller} data-cursor-native className="max-h-44 space-y-0.5 overflow-y-auto px-3 pb-3 pl-11">
              {shown.map((l, i) => (
                <LogRow key={i} log={l} last={i === shown.length - 1} />
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.li>
  )
}

export function AgentTimeline({ sim }: { sim: SimulationApi }) {
  const idle = sim.state.phase === 'idle' || sim.state.phase === 'running'
  return (
    <div className="relative">
      <AnimatePresence mode="wait" initial={false}>
        {idle ? (
          <motion.div
            key="idle"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="px-3 py-2"
          >
            <ol className="space-y-1">
              {AGENT_STEPS.map((s, i) => (
                <li key={s.id} className="flex items-center gap-3 py-1.5">
                  <span className="w-5 text-center font-mono text-[10px] text-ink-3">{String(i + 1).padStart(2, '0')}</span>
                  <span className="tracking-ui text-[13px] text-ink-3">{s.title}</span>
                </li>
              ))}
            </ol>
            <p className="mt-4 border-t border-white/[0.06] pt-3 font-mono text-[11px] leading-relaxed text-ink-3">
              {sim.state.phase === 'running'
                ? 'Pipeline executing. Agent subscribes to the run and stays dormant until a job fails.'
                : 'LangGraph state machine is dormant. It wakes on a failed workflow_run webhook, never on a timer.'}
            </p>
          </motion.div>
        ) : (
          <motion.ol key="live" initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-1">
            {AGENT_STEPS.map((s, i) => (
              <StepRow key={s.id} id={s.id} index={i} sim={sim} />
            ))}
          </motion.ol>
        )}
      </AnimatePresence>
    </div>
  )
}
