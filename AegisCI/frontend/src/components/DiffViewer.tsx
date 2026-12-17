import {
  AnimatePresence,
  LayoutGroup,
  animate,
  motion,
  useMotionValue,
  useTransform,
  type AnimationPlaybackControls,
} from 'framer-motion'
import { AlertTriangle, Check, FileCode2, GitMerge, GitPullRequest, RotateCcw, ShieldCheck, Undo2 } from 'lucide-react'
import { useEffect, useRef, type KeyboardEvent, type ReactNode } from 'react'
import type { RiskLevel, Scenario } from '../data/scenarios'
import type { SimulationApi } from '../hooks/usePipelineSimulation'
import { cn } from '../lib/format'
import { prLabel } from '../lib/liveRun'
import { SPRING } from '../lib/motion'
import { MagneticButton } from './fx/MagneticButton'

const HOLD_MS = 1200

export function RiskMeter({ level, score }: { level: RiskLevel; score: number }) {
  const color = level === 'LOW' ? 'bg-emerald' : level === 'MEDIUM' ? 'bg-amber' : 'bg-crimson'
  const text = level === 'LOW' ? 'text-emerald' : level === 'MEDIUM' ? 'text-amber' : 'text-crimson'
  return (
    <div className="flex items-center gap-2.5" title={`Deployment risk ${score}/100`}>
      <span className="text-[11px] text-ink-3">Blast radius</span>
      <div className="flex gap-[3px]">
        {Array.from({ length: 10 }).map((_, i) => (
          <motion.span
            key={i}
            initial={{ scaleY: 0.3, opacity: 0.3 }}
            animate={{ scaleY: 1, opacity: 1 }}
            transition={{ ...SPRING, delay: 0.25 + i * 0.03 }}
            className={cn('h-3 w-[5px] rounded-[1.5px]', i < Math.round(score / 10) ? color : 'bg-white/[0.08]')}
          />
        ))}
      </div>
      <span className={cn('font-mono text-[11px] font-semibold tracking-wider', text)}>{level}</span>
    </div>
  )
}

function DiffBody({ sc }: { sc: Scenario }) {
  const addOrder = new Map<number, number>()
  sc.patch.diff.forEach((l, i) => l.kind === 'add' && addOrder.set(i, addOrder.size))
  // The "money line": the last change in the patch is the root-cause fix.
  let primaryAdd = -1
  sc.patch.diff.forEach((l, i) => l.kind === 'add' && (primaryAdd = i))
  let primaryStart = primaryAdd
  while (primaryStart > 0 && sc.patch.diff[primaryStart - 1].kind !== 'ctx' && sc.patch.diff[primaryStart - 1].kind !== 'hunk') primaryStart--
  const scroller = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const el = scroller.current
    if (!el) return
    const t = window.setTimeout(() => {
      const row = el.querySelector<HTMLElement>('[data-primary]')
      if (!row) return
      let y = 0
      let n: HTMLElement | null = row
      while (n && n !== el) {
        y += n.offsetTop
        n = n.offsetParent as HTMLElement | null
      }
      el.scrollTo({ top: Math.max(0, y - el.clientHeight / 2 + 20), behavior: 'smooth' })
    }, 450)
    return () => window.clearTimeout(t)
  }, [sc.id])

  return (
    <div ref={scroller} data-cursor-native className="relative min-h-0 flex-1 overflow-auto py-2 font-mono text-[12px] leading-[1.7]">
      <table className="w-full border-collapse">
        <tbody>
          {sc.patch.diff.map((l, i) => {
            if (l.kind === 'hunk')
              return (
                <tr key={i}>
                  <td colSpan={3} className="bg-white/[0.025] px-4 py-0.5 text-[11px] text-ink-3">
                    {l.text}
                  </td>
                </tr>
              )
            const isAdd = l.kind === 'add'
            const isDel = l.kind === 'del'
            const delay = isAdd ? 0.35 + (addOrder.get(i) ?? 0) * 0.16 : 0
            const primary = i >= primaryStart && i <= primaryAdd
            return (
              <motion.tr
                key={i}
                data-primary={i === primaryStart ? '' : undefined}
                initial={isAdd ? { opacity: 0, x: -6 } : { opacity: 0 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ duration: isAdd ? 0.35 : 0.2, delay: isAdd ? delay : i * 0.012, ease: 'easeOut' }}
                className={cn(
                  isAdd && 'bg-emerald-500/10 text-emerald-300',
                  isDel && 'bg-red-500/10 text-red-300',
                  !isAdd && !isDel && 'text-ink-2',
                  primary && isAdd && 'shadow-[inset_2px_0_0_#10B981]',
                  primary && isDel && 'shadow-[inset_2px_0_0_#EF4444]',
                )}
              >
                <td className="w-10 select-none pl-3 pr-1 text-right align-top text-[10.5px] text-ink-3/70">{l.oldNo ?? ''}</td>
                <td className="w-10 select-none pr-2 text-right align-top text-[10.5px] text-ink-3/70">{l.newNo ?? ''}</td>
                <td className="whitespace-pre pr-4">
                  <span className={cn('mr-2 inline-block w-2 select-none', isAdd ? 'text-emerald' : isDel ? 'text-crimson' : 'text-transparent')}>
                    {isAdd ? '+' : isDel ? '−' : ' '}
                  </span>
                  {l.text}
                  {primary && i === primaryAdd && (
                    <motion.span
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      transition={{ delay: delay + 0.4 }}
                      className="ml-3 rounded bg-emerald/15 px-1.5 py-px font-sans text-[10px] font-medium uppercase tracking-wider text-emerald"
                    >
                      root-cause fix
                    </motion.span>
                  )}
                </td>
              </motion.tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function HoldToApprove({ onComplete, disabled }: { onComplete: () => void; disabled?: boolean }) {
  const progress = useMotionValue(0)
  const ctrl = useRef<AnimationPlaybackControls | null>(null)
  const scale = useTransform(progress, [0, 1], [1, 0.965])
  const pct = useTransform(progress, (v) => `${Math.round(v * 100)}%`)
  const holding = useRef(false)

  const start = () => {
    if (disabled || holding.current) return
    holding.current = true
    ctrl.current?.stop()
    ctrl.current = animate(progress, 1, {
      duration: (HOLD_MS / 1000) * (1 - progress.get()),
      ease: 'linear',
      onComplete: () => {
        holding.current = false
        onComplete()
      },
    })
  }
  const cancel = () => {
    if (!holding.current) return
    holding.current = false
    ctrl.current?.stop()
    ctrl.current = animate(progress, 0, { type: 'spring', stiffness: 300, damping: 30 })
  }
  const onKeyDown = (e: KeyboardEvent) => {
    if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) {
      e.preventDefault()
      start()
    }
  }
  const onKeyUp = (e: KeyboardEvent) => {
    if (e.key === ' ' || e.key === 'Enter') cancel()
  }

  return (
    <motion.div layoutId="hitl-action" transition={SPRING} className="flex-1" style={{ borderRadius: 10 }}>
      <MagneticButton
        type="button"
        data-cursor="HOLD"
        onPointerDown={(e) => {
          ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
          start()
        }}
        onPointerUp={cancel}
        onPointerCancel={cancel}
        onLostPointerCapture={cancel}
        onKeyDown={onKeyDown}
        onKeyUp={onKeyUp}
        onContextMenu={(e) => e.preventDefault()}
        style={{ scale }}
        className="relative flex h-11 w-full select-none items-center justify-center gap-2 overflow-hidden rounded-[10px] border border-emerald/40 bg-[#0c1512] text-[13px] font-medium text-ink outline-none focus-visible:ring-1 focus-visible:ring-emerald/60"
      >
        <motion.span
          aria-hidden
          className="absolute inset-y-0 left-0 w-full origin-left bg-emerald/25"
          style={{ scaleX: progress }}
        />
        <motion.span aria-hidden className="absolute bottom-0 left-0 h-[2px] w-full origin-left bg-emerald" style={{ scaleX: progress }} />
        <GitMerge className="relative size-4 text-emerald" />
        <span className="tracking-ui relative">Hold to Merge &amp; Deploy</span>
        <motion.span className="relative w-9 text-right font-mono text-[11px] tabular-nums text-emerald/80">{pct}</motion.span>
      </MagneticButton>
    </motion.div>
  )
}

export function DiffViewer({ sim }: { sim: SimulationApi }) {
  const { state, scenario: sc } = sim
  const { phase, patchReady } = state
  const drafting = !patchReady && (phase === 'agent' || phase === 'failed')

  if (!patchReady) {
    return (
      <div className="flex h-full flex-col">
        <Header title="Patch" right={null} />
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-8 text-center">
          {drafting ? (
            <div className="w-full max-w-sm space-y-2.5">
              {[72, 54, 88, 40, 64].map((w, i) => (
                <div key={i} className="relative h-2.5 overflow-hidden rounded bg-white/[0.04]" style={{ width: `${w}%` }}>
                  <div className="scan-shimmer" />
                </div>
              ))}
              <p className="pt-3 font-mono text-[11px] text-amber/80">Agent is drafting a minimal patch…</p>
            </div>
          ) : (
            <>
              <div className="grid size-10 place-items-center rounded-lg border border-white/[0.08] bg-surface-2">
                <FileCode2 className="size-4 text-ink-3" />
              </div>
              <p className="tracking-ui text-[13px] text-ink-2">No patch drafted</p>
              <p className="max-w-xs text-[12px] leading-relaxed text-ink-3">
                {phase === 'running'
                  ? 'Run in progress. A diff appears here the moment the agent has a verified fix.'
                  : 'Inject a failure to watch the agent observe, diagnose and patch it end to end.'}
              </p>
            </>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-3 border-b border-white/[0.06] px-4 py-3">
        <FileCode2 className="size-4 shrink-0 text-ink-2" />
        <span className="min-w-0 truncate font-mono text-[12px] text-ink">{sc.patch.file}</span>
        <span className="font-mono text-[11px] text-emerald">+{sc.patch.additions}</span>
        <span className="-ml-2 font-mono text-[11px] text-crimson">−{sc.patch.deletions}</span>
        <span className="ml-auto flex items-center gap-1.5 rounded-md border border-white/[0.08] px-2 py-0.5">
          <span className="text-[11px] text-ink-3">Confidence</span>
          <span className="font-mono text-[12px] font-medium text-ink">{sc.confidence}%</span>
        </span>
      </div>
      <div className="flex items-center justify-between gap-3 border-b border-white/[0.06] px-4 py-2">
        <span className="tracking-ui min-w-0 truncate text-[12px] text-ink-2">{sc.patch.title}</span>
        <RiskMeter level={sc.risk.level} score={sc.risk.score} />
      </div>

      <DiffBody sc={sc} />

      <div className="border-t border-white/[0.06] px-4 py-3">
        <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1.5">
          <span className="flex items-center gap-1.5 text-[11px] text-ink-3">
            <ShieldCheck className="size-3.5 text-ink-2" /> Guardrails
          </span>
          {sc.guardrails.map((g, i) => (
            <motion.span
              key={g.label}
              initial={{ opacity: 0, y: 3 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.6 + i * 0.08 }}
              className="flex items-center gap-1 text-[11px] text-ink-3"
            >
              {g.ok === false ? (
                <AlertTriangle className="size-3 text-amber" strokeWidth={2.5} />
              ) : (
                <Check className="size-3 text-emerald" strokeWidth={2.5} />
              )}
              {g.label}
              <span className="font-mono text-ink-2">{g.value}</span>
            </motion.span>
          ))}
        </div>
        <LayoutGroup>
          <div className="flex items-center gap-2">
            <AnimatePresence mode="popLayout" initial={false}>
              {phase === 'awaiting' && (
                <motion.div key="gate" className="flex flex-1 items-center gap-2" exit={{ opacity: 0 }}>
                  <HoldToApprove onComplete={sim.approve} />
                  <MagneticButton
                    type="button"
                    data-cursor="ROLLBACK"
                    onClick={sim.reject}
                    className="flex h-11 items-center gap-2 rounded-[10px] border border-white/[0.08] bg-surface-2 px-4 text-[13px] text-ink-2 transition-colors hover:border-crimson/40 hover:text-ink"
                  >
                    <Undo2 className="size-4" />
                    <span className="tracking-ui">Reject</span>
                  </MagneticButton>
                </motion.div>
              )}
              {(phase === 'merging' || phase === 'rerunning') && (
                <motion.div
                  key="busy"
                  layoutId="hitl-action"
                  transition={SPRING}
                  style={{ borderRadius: 999 }}
                  className="mx-auto flex h-11 items-center gap-2.5 border border-emerald/30 bg-[#0c1512] px-5"
                >
                  <span className="block size-4 animate-spin rounded-full border-[1.5px] border-emerald border-t-transparent" />
                  <span className="font-mono text-[12px] text-emerald">
                    {phase === 'merging' ? `Merging ${prLabel(sc)}` : 'Re-running pipeline'}
                  </span>
                </motion.div>
              )}
              {phase === 'healed' && (
                <motion.div
                  key="done"
                  layoutId="hitl-action"
                  transition={SPRING}
                  style={{ borderRadius: 10 }}
                  className="flex h-11 flex-1 items-center gap-2.5 border border-emerald/30 bg-emerald/[0.08] px-4"
                >
                  <GitPullRequest className="size-4 text-emerald" />
                  <span className="tracking-ui text-[13px] text-ink">{prLabel(sc)} merged</span>
                  <span className="font-mono text-[11px] text-ink-3">squash · {sc.patch.branch}</span>
                  <span className="ml-auto font-mono text-[11px] text-emerald">pipeline healed</span>
                </motion.div>
              )}
              {phase === 'rolledback' && (
                <motion.div
                  key="rb"
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="flex h-11 flex-1 items-center gap-2.5 rounded-[10px] border border-white/[0.08] bg-surface-2 px-4"
                >
                  <RotateCcw className="size-4 text-ink-2" />
                  <span className="tracking-ui text-[13px] text-ink-2">
                    {sc.repo ? 'Patch not merged · main left unchanged' : 'Patch rejected · prod stays on last green release'}
                  </span>
                  {!sc.repo && <span className="ml-auto font-mono text-[11px] text-ink-3">v2.14.2</span>}
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </LayoutGroup>
      </div>
    </div>
  )
}

function Header({ title, right }: { title: string; right: ReactNode }) {
  return (
    <div className="flex items-center justify-between border-b border-white/[0.06] px-4 py-3">
      <span className="tracking-ui text-[13px] font-medium text-ink">{title}</span>
      {right}
    </div>
  )
}
