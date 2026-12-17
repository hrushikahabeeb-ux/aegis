import { AnimatePresence, motion } from 'framer-motion'
import {
  Bot,
  Check,
  Container,
  FlaskConical,
  GitCommitHorizontal,
  GitPullRequest,
  Hammer,
  Rocket,
  Undo2,
  X,
} from 'lucide-react'
import { useLayoutEffect, useRef, useState, type ComponentType } from 'react'
import { STAGES, type StageId } from '../data/scenarios'
import type { SimulationApi, StageStatus } from '../hooks/usePipelineSimulation'
import { cn, fmtElapsed, fmtMinutes, fmtSecs } from '../lib/format'
import { prLabel } from '../lib/liveRun'
import { SPRING } from '../lib/motion'
import { useSpotlight } from './fx/SpotlightCard'

const ICONS: Record<StageId, ComponentType<{ className?: string; strokeWidth?: number }>> = {
  commit: GitCommitHorizontal,
  build: Hammer,
  test: FlaskConical,
  docker: Container,
  deploy: Rocket,
}

const NODE_W = 164
const NODE_H = 66
const MAIN_Y = 86
const AGENT_Y = 228
const AGENT_W = 228
const AGENT_H = 58
const HEIGHT = 300
const MIN_W = 860

const COLORS = {
  white: 'rgba(250,250,250,0.95)',
  emerald: '#10B981',
  crimson: '#EF4444',
  amber: '#F59E0B',
}

type EdgeState = 'idle' | 'flow' | 'done' | 'halted' | 'healed' | 'healflow'

function edgeState(a: StageStatus, b: StageStatus): EdgeState {
  if (b === 'rerunning') return 'healflow'
  if (b === 'healed') return 'healed'
  if (a === 'failed' || a === 'halted' || a === 'rolledback') return 'halted'
  if (b === 'running') return 'flow'
  if ((a === 'passed' || a === 'healed') && (b === 'passed' || b === 'failed')) return 'done'
  return 'idle'
}

function Beam({ d, color, duration, delay = 0, width = 2 }: { d: string; color: string; duration: number; delay?: number; width?: number }) {
  return (
    <g>
      <motion.path
        d={d}
        pathLength={1}
        fill="none"
        stroke={color}
        strokeOpacity={0.22}
        strokeWidth={width + 3.5}
        strokeLinecap="round"
        strokeDasharray="0.3 1"
        initial={{ strokeDashoffset: 0.3 }}
        animate={{ strokeDashoffset: -1 }}
        transition={{ duration, delay, repeat: Infinity, ease: [0.45, 0, 0.55, 1], repeatDelay: 0.15 }}
      />
      <motion.path
        d={d}
        pathLength={1}
        fill="none"
        stroke={color}
        strokeWidth={width}
        strokeLinecap="round"
        strokeDasharray="0.24 1"
        initial={{ strokeDashoffset: 0.24 }}
        animate={{ strokeDashoffset: -1 }}
        transition={{ duration, delay, repeat: Infinity, ease: [0.45, 0, 0.55, 1], repeatDelay: 0.15 }}
      />
    </g>
  )
}

function Edge({ d, state }: { d: string; state: EdgeState }) {
  const base =
    state === 'halted'
      ? { stroke: 'rgba(239,68,68,0.35)', dash: '3 5' }
      : state === 'healed' || state === 'healflow'
        ? { stroke: 'rgba(16,185,129,0.45)', dash: undefined }
        : state === 'done'
          ? { stroke: 'rgba(255,255,255,0.28)', dash: undefined }
          : { stroke: 'rgba(255,255,255,0.12)', dash: undefined }
  return (
    <g>
      <path d={d} fill="none" stroke={base.stroke} strokeWidth={1} strokeDasharray={base.dash} />
      {state === 'flow' && <Beam d={d} color={COLORS.white} duration={0.9} />}
      {state === 'done' && <Beam d={d} color={COLORS.white} duration={1.6} width={1.6} />}
      {state === 'healflow' && <Beam d={d} color={COLORS.emerald} duration={0.8} />}
      {state === 'healed' && <Beam d={d} color={COLORS.emerald} duration={1.8} width={1.6} />}
    </g>
  )
}

function StatusGlyph({ status }: { status: StageStatus }) {
  if (status === 'running' || status === 'rerunning')
    return (
      <span
        className={cn(
          'block size-3.5 animate-spin rounded-full border-[1.5px] border-t-transparent',
          status === 'rerunning' ? 'border-emerald' : 'border-ink-2',
        )}
        style={{ borderTopColor: 'transparent' }}
      />
    )
  if (status === 'passed')
    return (
      <span className="grid size-4 place-items-center rounded-full bg-emerald/12 text-emerald">
        <Check className="size-2.5" strokeWidth={3} />
      </span>
    )
  if (status === 'healed')
    return (
      <span className="grid size-4 place-items-center rounded-full bg-emerald text-obsidian">
        <Check className="size-2.5" strokeWidth={3.5} />
      </span>
    )
  if (status === 'failed')
    return (
      <span className="grid size-4 place-items-center rounded-full bg-crimson text-obsidian">
        <X className="size-2.5" strokeWidth={3.5} />
      </span>
    )
  if (status === 'rolledback') return <Undo2 className="size-3.5 text-ink-2" />
  return <span className="block size-1.5 rounded-full bg-ink-3" />
}

function StageNode({
  id,
  status,
  ms,
  selected,
  x,
  onSelect,
  release,
  commitSha,
}: {
  id: StageId
  status: StageStatus
  ms?: number
  selected: boolean
  x: number
  onSelect: (id: StageId) => void
  release: string
  commitSha?: string
}) {
  const ref = useRef<HTMLButtonElement>(null)
  useSpotlight(ref)
  const def = STAGES.find((s) => s.id === id)!
  const Icon = ICONS[id]
  const failed = status === 'failed'
  const healed = status === 'healed' || status === 'rerunning'

  return (
    <motion.button
      ref={ref}
      type="button"
      data-cursor="INSPECT"
      onClick={() => onSelect(id)}
      aria-label={`${def.label}: ${status}`}
      aria-pressed={selected}
      className={cn(
        'spotlight absolute flex items-center gap-3 rounded-[10px] px-3 text-left outline-none',
        'focus-visible:ring-1 focus-visible:ring-white/40',
        failed && '!border-crimson/60 !bg-[#1a0f10]',
        healed && '!border-emerald/45 !bg-[#0d1714]',
        status === 'running' && '!border-white/25',
        selected && !failed && !healed && '!border-white/30',
      )}
      style={{ left: x - NODE_W / 2, top: MAIN_Y - NODE_H / 2, width: NODE_W, height: NODE_H, background: undefined }}
      initial={false}
      animate={{
        x: failed ? [-4, 4, -3, 3, 0] : 0,
        opacity: status === 'halted' ? 0.38 : status === 'rolledback' ? 0.6 : 1,
        scale: status === 'running' || status === 'rerunning' ? 1.025 : 1,
      }}
      transition={{ x: { duration: 0.42, ease: 'easeOut' }, default: SPRING }}
      whileTap={{ scale: 0.98 }}
    >
      <span
        className={cn(
          'grid size-8 shrink-0 place-items-center rounded-md border',
          failed
            ? 'border-crimson/30 bg-crimson/12 text-crimson'
            : healed
              ? 'border-emerald/30 bg-emerald/12 text-emerald'
              : 'border-white/[0.08] bg-surface-2 text-ink-2',
        )}
      >
        <Icon className="size-4" strokeWidth={1.75} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="tracking-ui block truncate text-[13px] font-medium text-ink">{def.label}</span>
        <span className={cn('block truncate pr-5 font-mono text-[10.5px]', id === 'deploy' && status === 'healed' ? 'text-emerald' : 'text-ink-3')}>
          {status === 'failed' ? 'exit 1' : id === 'deploy' && status === 'healed' ? release : ms ? fmtSecs(ms) : id === 'commit' && commitSha ? commitSha : def.sub}
        </span>
      </span>
      <span className="absolute bottom-2.5 right-2.5">
        <StatusGlyph status={status} />
      </span>
      {selected && (
        <motion.span
          layoutId="node-selected"
          className="absolute -bottom-[9px] left-1/2 h-[2px] w-6 -translate-x-1/2 rounded-full bg-ink"
          transition={SPRING}
        />
      )}
    </motion.button>
  )
}

const AGENT_LABEL: Record<string, string> = {
  failed: 'Waking up',
  agent: 'Reasoning',
  awaiting: 'Needs approval',
  merging: 'Merging patch',
  rerunning: 'Verifying',
  healed: 'Healed',
  rolledback: 'Rolled back',
}

function AgentNode({ x, phase, currentStep }: { x: number; phase: string; currentStep: string }) {
  const ref = useRef<HTMLDivElement>(null)
  useSpotlight(ref)
  const done = phase === 'healed'
  const busy = phase === 'agent' || phase === 'merging' || phase === 'rerunning' || phase === 'failed'
  return (
    <motion.div
      ref={ref}
      initial={{ opacity: 0, y: -24, scale: 0.92 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: -12, scale: 0.96 }}
      transition={SPRING}
      className={cn(
        'spotlight absolute flex items-center gap-3 rounded-[12px] px-3',
        done ? '!border-emerald/40 !bg-[#0d1714]' : phase === 'rolledback' ? '' : '!border-amber/40 !bg-[#17130b]',
      )}
      style={{ left: x - AGENT_W / 2, top: AGENT_Y - AGENT_H / 2, width: AGENT_W, height: AGENT_H }}
      data-cursor="AGENT"
    >
      <span
        className={cn(
          'relative grid size-8 place-items-center rounded-md border',
          done ? 'border-emerald/30 bg-emerald/12 text-emerald' : 'border-amber/30 bg-amber/12 text-amber',
          phase === 'rolledback' && '!border-white/10 !bg-surface-2 !text-ink-2',
        )}
      >
        <Bot className="size-4" strokeWidth={1.75} />
        {busy && (
          <svg className="absolute -inset-[3px] animate-spin" viewBox="0 0 38 38" style={{ animationDuration: '1.6s' }}>
            <circle cx="19" cy="19" r="17.5" fill="none" stroke="currentColor" strokeOpacity="0.6" strokeWidth="1" strokeDasharray="14 96" strokeLinecap="round" />
          </svg>
        )}
      </span>
      <span className="min-w-0">
        <span className="tracking-ui block text-[13px] font-medium text-ink">Aegis Agent</span>
        <span className={cn('block truncate font-mono text-[10.5px]', done ? 'text-emerald' : phase === 'rolledback' ? 'text-ink-2' : 'text-amber')}>
          {AGENT_LABEL[phase] ?? 'Idle'}
          {phase !== 'awaiting' && ` · ${currentStep}`}
        </span>
      </span>
    </motion.div>
  )
}

export function PipelineGraph({ sim, currentStepLabel }: { sim: SimulationApi; currentStepLabel: string }) {
  const { state, scenario } = sim
  const wrap = useRef<HTMLDivElement>(null)
  const [cw, setCw] = useState(1000)
  const width = Math.max(MIN_W, cw)
  const scale = cw < MIN_W ? cw / MIN_W : 1

  useLayoutEffect(() => {
    const el = wrap.current!
    const ro = new ResizeObserver(([e]) => setCw(e.contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const pad = 24 + NODE_W / 2
  const step = (width - pad * 2) / (STAGES.length - 1)
  const xs = STAGES.map((_, i) => pad + i * step)
  const failIdx = STAGES.findIndex((s) => s.id === scenario.failingStage)
  // Live GitHub incidents show the real merge, not the demo release tag.
  const liveRelease = scenario.repo ? (scenario.patch.pr > 0 ? `PR #${scenario.patch.pr}` : 'fix') : null
  const fx = xs[failIdx]
  const agentVisible = state.phase !== 'idle' && state.phase !== 'running'
  const healing = state.phase === 'merging' || state.phase === 'rerunning' || state.phase === 'healed'
  const branchVisible = state.phase === 'rerunning' || state.phase === 'healed' || (state.phase === 'merging' && state.steps.merge.revealed >= 2)

  // Healed branch: agent → PR chip → merges back into the main line after the failed stage
  const chipX = fx + step * 0.5
  const branchD = `M ${fx + AGENT_W / 2} ${AGENT_Y} H ${chipX - 18} Q ${chipX} ${AGENT_Y} ${chipX} ${AGENT_Y - 18} V ${MAIN_Y + 14} Q ${chipX} ${MAIN_Y} ${chipX + 14} ${MAIN_Y}`
  const traceD = `M ${fx} ${MAIN_Y + NODE_H / 2 + 2} V ${AGENT_Y - AGENT_H / 2 - 2}`


  return (
    <div ref={wrap} className="relative w-full overflow-hidden" style={{ height: HEIGHT * scale }}>
      <div className="relative origin-top-left" style={{ width, height: HEIGHT, transform: scale < 1 ? `scale(${scale})` : undefined }}>
        <svg className="absolute inset-0" width={width} height={HEIGHT} aria-hidden>
          {STAGES.slice(0, -1).map((s, i) => {
            const a = state.stages[s.id]
            const b = state.stages[STAGES[i + 1].id]
            const d = `M ${xs[i] + NODE_W / 2 + 2} ${MAIN_Y} H ${xs[i + 1] - NODE_W / 2 - 2}`
            return <Edge key={s.id} d={d} state={edgeState(a, b)} />
          })}

          <AnimatePresence>
            {agentVisible && (
              <motion.g key={`trace-${state.runId}`} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                <motion.path
                  d={traceD}
                  fill="none"
                  stroke={healing ? COLORS.emerald : state.phase === 'rolledback' ? 'rgba(255,255,255,0.2)' : COLORS.amber}
                  strokeOpacity={0.8}
                  strokeWidth={1.25}
                  strokeDasharray="4 5"
                  initial={{ pathLength: 0 }}
                  animate={{ pathLength: 1, strokeDashoffset: [0, -18] }}
                  transition={{
                    pathLength: { duration: 0.5, ease: 'easeOut' },
                    strokeDashoffset: { duration: 0.8, repeat: Infinity, ease: 'linear' },
                  }}
                />
              </motion.g>
            )}
          </AnimatePresence>

          <AnimatePresence>
            {branchVisible && (
              <motion.g key="branch" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                <motion.path
                  d={branchD}
                  fill="none"
                  stroke="rgba(16,185,129,0.5)"
                  strokeWidth={1.25}
                  initial={{ pathLength: 0 }}
                  animate={{ pathLength: 1 }}
                  transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1] }}
                />
                <Beam d={branchD} color={COLORS.emerald} duration={1.4} delay={0.9} />
              </motion.g>
            )}
          </AnimatePresence>
        </svg>

        {STAGES.map((s, i) => (
          <StageNode
            key={s.id}
            id={s.id}
            status={state.stages[s.id]}
            ms={state.stageMs[s.id]}
            selected={state.selectedStage === s.id}
            x={xs[i]}
            onSelect={sim.selectStage}
            release={liveRelease ?? 'v2.14.3'}
            commitSha={scenario.repo ? scenario.commit.sha : undefined}
          />
        ))}

        <AnimatePresence>
          {agentVisible && (
            <AgentNode key="agent" x={fx} phase={state.phase} currentStep={currentStepLabel} />
          )}
        </AnimatePresence>

        <AnimatePresence>
          {branchVisible && (
            <motion.a
              key="chip"
              href="#"
              onClick={(e) => e.preventDefault()}
              data-cursor="VIEW PR"
              initial={{ opacity: 0, scale: 0.85 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0 }}
              transition={{ ...SPRING, delay: 0.45 }}
              className="absolute flex items-center gap-1.5 whitespace-nowrap rounded-full border border-emerald/40 bg-[#0d1714] px-2.5 py-1 font-mono text-[11px] text-emerald"
              style={{ left: chipX - 66, top: (MAIN_Y + AGENT_Y) / 2 - 12, width: 132, justifyContent: 'center' }}
            >
              <GitPullRequest className="size-3" />
              Patch {prLabel(scenario)}
            </motion.a>
          )}
        </AnimatePresence>

        {/* Victory sweep along the whole pipeline once it is healed */}
        <svg className="pointer-events-none absolute inset-0" width={width} height={HEIGHT} aria-hidden>
          {state.phase === 'healed' && (
            <motion.path
              key={`sweep-${state.runId}`}
              d={`M ${xs[0] - NODE_W / 2} ${MAIN_Y + NODE_H / 2 + 10} H ${xs[xs.length - 1] + NODE_W / 2}`}
              pathLength={1}
              fill="none"
              stroke={COLORS.emerald}
              strokeWidth={2}
              strokeLinecap="round"
              strokeDasharray="0.35 1.4"
              initial={{ strokeDashoffset: 0.35, opacity: 1 }}
              animate={{ strokeDashoffset: -1.05, opacity: [1, 1, 0] }}
              transition={{ duration: 1.6, ease: [0.22, 1, 0.36, 1] }}
            />
          )}
        </svg>

        <AnimatePresence>
          {state.phase === 'healed' && state.failedAt && state.healedAt && (
            <motion.div
              key="victory"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              transition={{ ...SPRING, delay: 0.5 }}
              className="absolute flex items-center gap-4 rounded-xl border border-emerald/30 bg-[#0b1411]/95 px-4 py-3"
              style={failIdx >= 2 ? { left: 24, top: AGENT_Y - 36 } : { right: 24, top: AGENT_Y - 36 }}
            >
              <div>
                <div className="text-[10.5px] uppercase tracking-[0.14em] text-emerald/80">Recovered in</div>
                <div className="font-mono text-[26px] font-semibold leading-tight tabular-nums text-ink">
                  {fmtElapsed(state.healedAt - state.failedAt)}
                </div>
              </div>
              <div className="h-10 w-px bg-white/[0.08]" />
              <div className="space-y-0.5 text-[12px]">
                <div className="text-ink-3">
                  Manual median <span className="font-mono text-ink-2 line-through decoration-crimson/70">{fmtMinutes(scenario.manualMttrMin)}</span>
                </div>
                <div className="font-mono text-emerald">{liveRelease ? `${liveRelease} · main is green` : 'v2.14.3 live · prod-eu'}</div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {state.phase === 'idle' && (
          <div className="pointer-events-none absolute inset-x-0 flex justify-center" style={{ top: AGENT_Y - 24 }}>
            <div className="flex items-center gap-2 rounded-full border border-white/[0.06] bg-surface/80 px-3 py-1.5 font-mono text-[11px] text-ink-3 backdrop-blur">
              <span className="size-1.5 rounded-full bg-ink-3" />
              Agent standing by · listening for <span className="text-ink-2">workflow_run</span> webhooks
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
