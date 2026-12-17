import { AnimatePresence, motion } from 'framer-motion'
import { Check, ChevronDown, Command, GitBranch, Presentation, RotateCcw, Zap } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { SCENARIOS, type Scenario } from '../data/scenarios'
import type { Phase, SimulationApi } from '../hooks/usePipelineSimulation'
import { cn, fmtElapsed } from '../lib/format'
import type { LiveStatus } from '../lib/liveBackend'
import { SPRING } from '../lib/motion'
import { MagneticButton } from './fx/MagneticButton'

export function Logo() {
  return (
    <svg viewBox="0 0 24 24" className="size-[22px]" aria-hidden>
      <path d="M12 2.5 20 6v5.6c0 4.9-3.4 8.4-8 9.9-4.6-1.5-8-5-8-9.9V6l8-3.5Z" fill="none" stroke="#FAFAFA" strokeWidth="1.5" strokeLinejoin="round" />
      <path d="m8.6 12.1 2.3 2.3 4.4-4.8" fill="none" stroke="#10B981" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/** Writes elapsed time straight into the DOM every frame. No re-renders. */
function ElapsedTimer({ startedAt, endedAt }: { startedAt: number | null; endedAt: number | null }) {
  const ref = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    let raf = 0
    const tick = () => {
      if (ref.current) ref.current.textContent = startedAt ? fmtElapsed((endedAt ?? Date.now()) - startedAt) : '00:00.0'
      if (startedAt && !endedAt) raf = requestAnimationFrame(tick)
    }
    tick()
    return () => cancelAnimationFrame(raf)
  }, [startedAt, endedAt])
  return <span ref={ref} className="tabular-nums" />
}

const STATUS: Record<Phase, { label: string; dot: string; text: string }> = {
  idle: { label: 'Healthy', dot: 'bg-emerald text-emerald', text: 'text-ink-2' },
  running: { label: 'Running', dot: 'bg-ink-2 text-ink-2', text: 'text-ink-2' },
  failed: { label: 'Failed', dot: 'bg-crimson text-crimson', text: 'text-crimson' },
  agent: { label: 'Agent reasoning', dot: 'bg-amber text-amber', text: 'text-amber' },
  awaiting: { label: 'Approval needed', dot: 'bg-amber text-amber', text: 'text-amber' },
  merging: { label: 'Merging patch', dot: 'bg-emerald text-emerald', text: 'text-emerald' },
  rerunning: { label: 'Verifying', dot: 'bg-emerald text-emerald', text: 'text-emerald' },
  healed: { label: 'Healed', dot: 'bg-emerald text-emerald', text: 'text-emerald' },
  rolledback: { label: 'Rolled back', dot: 'bg-ink-2 text-ink-2', text: 'text-ink-2' },
}

function ScenarioMenu({ value, onSelect }: { value: Scenario['id']; onSelect: (id: Scenario['id']) => void }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (e: PointerEvent) => !ref.current?.contains(e.target as Node) && setOpen(false)
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    window.addEventListener('pointerdown', close)
    window.addEventListener('keydown', esc)
    return () => {
      window.removeEventListener('pointerdown', close)
      window.removeEventListener('keydown', esc)
    }
  }, [open])
  const current = SCENARIOS.find((s) => s.id === value)!

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex h-8 items-center gap-2 rounded-l-lg border border-r-0 border-white/[0.08] bg-surface px-2.5 text-[12px] text-ink-2 transition-colors hover:text-ink"
      >
        <span className="font-mono text-ink-3">{current.index}.</span>
        <span className="tracking-ui hidden max-w-[140px] truncate lg:inline">{current.name}</span>
        <ChevronDown className={cn('size-3.5 transition-transform', open && 'rotate-180')} />
      </button>
      <AnimatePresence>
        {open && (
          <motion.ul
            role="listbox"
            initial={{ opacity: 0, y: -4, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -4, scale: 0.98 }}
            transition={SPRING}
            className="absolute right-0 top-10 z-50 w-[300px] origin-top-right overflow-hidden rounded-xl border border-white/[0.1] bg-surface-2 p-1 shadow-[0_20px_60px_-16px_rgba(0,0,0,0.8)]"
          >
            <li className="px-2.5 pb-1 pt-1.5 text-[10.5px] uppercase tracking-[0.12em] text-ink-3">Failure scenario</li>
            {SCENARIOS.map((s) => (
              <li key={s.id}>
                <button
                  type="button"
                  role="option"
                  aria-selected={s.id === value}
                  onClick={() => {
                    onSelect(s.id)
                    setOpen(false)
                  }}
                  className="flex w-full items-start gap-3 rounded-lg px-2.5 py-2 text-left hover:bg-white/[0.05]"
                >
                  <kbd className="mt-0.5 rounded border border-white/[0.08] px-1.5 font-mono text-[10px] text-ink-3">{s.index}</kbd>
                  <span className="min-w-0 flex-1">
                    <span className="tracking-ui block text-[13px] text-ink">{s.name}</span>
                    <span className="block truncate font-mono text-[11px] text-ink-3">{s.short}</span>
                  </span>
                  {s.id === value && <Check className="mt-1 size-3.5 text-ink-2" />}
                </button>
              </li>
            ))}
          </motion.ul>
        )}
      </AnimatePresence>
    </div>
  )
}

export interface TopBarProps {
  sim: SimulationApi
  onOpenPalette: () => void
  stage: boolean
  onToggleStage: () => void
  mode: 'sim' | 'live'
  liveStatus: LiveStatus
  onModeChange: (m: 'sim' | 'live') => void
}

function ModeSwitch({ mode, liveStatus, onChange }: { mode: 'sim' | 'live'; liveStatus: LiveStatus; onChange: (m: 'sim' | 'live') => void }) {
  const dot =
    liveStatus === 'connected' ? 'bg-emerald' : liveStatus === 'connecting' ? 'bg-amber' : liveStatus === 'offline' ? 'bg-crimson' : 'bg-ink-3'
  return (
    <div role="radiogroup" aria-label="Data source" className="relative hidden h-8 items-center rounded-lg border border-white/[0.08] bg-surface p-0.5 lg:flex">
      {(['sim', 'live'] as const).map((m) => (
        <button
          key={m}
          type="button"
          role="radio"
          aria-checked={mode === m}
          onClick={() => onChange(m)}
          title={m === 'live' ? 'Stream real events from the FastAPI backend' : 'Client-side simulation (offline-safe)'}
          className={cn('relative flex h-full items-center gap-1.5 rounded-md px-2.5 text-[11.5px] transition-colors', mode === m ? 'text-ink' : 'text-ink-3 hover:text-ink-2')}
        >
          {mode === m && <motion.span layoutId="mode-pill" transition={SPRING} className="absolute inset-0 rounded-md bg-white/[0.08]" />}
          {m === 'live' && <span className={cn('relative size-1.5 rounded-full', dot)} />}
          <span className="tracking-ui relative">{m === 'sim' ? 'Simulated' : 'Live'}</span>
        </button>
      ))}
    </div>
  )
}

export function TopBar({ sim, onOpenPalette, stage, onToggleStage, mode, liveStatus, onModeChange }: TopBarProps) {
  const { state } = sim
  const st = STATUS[state.phase]
  const busy = state.phase !== 'idle' && state.phase !== 'healed' && state.phase !== 'rolledback'
  const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

  return (
    <header className="relative z-20 flex h-14 items-center gap-4 border-b border-white/[0.06] bg-obsidian/80 px-4 backdrop-blur-md md:px-5">
      {/* Left */}
      <div className="flex min-w-0 flex-1 items-center gap-3">
        <div className="flex items-center gap-2">
          <Logo />
          <span className="tracking-ui text-[15px] font-semibold text-ink">
            Aegis<span className="text-ink-2">CI</span>
          </span>
        </div>
        <span className="hidden h-4 w-px bg-white/[0.08] sm:block" />
        <div className="hidden min-w-0 items-center gap-2 rounded-full border border-white/[0.08] bg-surface py-1 pl-2 pr-2.5 sm:flex">
          <span className={cn('pulse-dot size-1.5 shrink-0 rounded-full', st.dot)} />
          <span className="truncate whitespace-nowrap font-mono text-[11.5px] text-ink-2">{sim.scenario.repo ?? 'org/payment-gateway-api'}</span>
          <span className="text-ink-3">·</span>
          <GitBranch className="size-3 shrink-0 text-ink-3" />
          <span className="font-mono text-[11.5px] text-ink-2">{sim.scenario.branch ?? 'main'}</span>
        </div>
        <AnimatePresence mode="wait">
          <motion.span
            key={st.label}
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.18 }}
            className={cn('tracking-ui hidden whitespace-nowrap text-[12px] xl:block', st.text)}
          >
            {st.label}
          </motion.span>
        </AnimatePresence>
      </div>

      {/* Center */}
      <div className="hidden items-center gap-3 font-mono text-[12px] md:flex">
        <span className="text-ink-3">run</span>
        <span className="text-ink">#run-{state.runId}</span>
        <span className="h-3 w-px bg-white/[0.1]" />
        <span className={cn(busy ? 'text-ink' : 'text-ink-2')}>
          <ElapsedTimer startedAt={state.startedAt} endedAt={state.endedAt} />
        </span>
        {sim.paused && (
          <span className="rounded bg-amber/12 px-1.5 py-0.5 text-[10px] uppercase tracking-wider text-amber">paused</span>
        )}
        {sim.speed !== 1 && !sim.paused && <span className="text-[11px] text-ink-3">{sim.speed}×</span>}
      </div>

      {/* Right */}
      <div className="flex flex-1 items-center justify-end gap-2">
        <ModeSwitch mode={mode} liveStatus={liveStatus} onChange={onModeChange} />
        <div className="flex items-center">
          <ScenarioMenu value={state.scenarioId} onSelect={sim.selectScenario} />
          <MagneticButton
            type="button"
            data-cursor="INJECT"
            onClick={() => sim.inject()}
            className="flex h-8 items-center gap-1.5 whitespace-nowrap rounded-r-lg bg-ink px-3 text-[12.5px] font-medium text-obsidian transition-colors hover:bg-white"
          >
            <Zap className="size-3.5" strokeWidth={2.25} />
            <span className="tracking-ui">Inject<span className="hidden sm:inline"> Failure</span></span>
          </MagneticButton>
        </div>
        <MagneticButton
          type="button"
          data-cursor="RESET"
          onClick={sim.reset}
          aria-label="Reset simulation"
          className="flex h-8 items-center gap-1.5 rounded-lg border border-white/[0.08] bg-surface px-2.5 text-[12.5px] text-ink-2 transition-colors hover:text-ink"
        >
          <RotateCcw className="size-3.5" />
          <span className="tracking-ui hidden lg:inline">Reset</span>
        </MagneticButton>
        <MagneticButton
          type="button"
          data-cursor={stage ? 'EXIT STAGE' : 'STAGE MODE'}
          onClick={onToggleStage}
          aria-pressed={stage}
          aria-label="Toggle stage mode"
          title="Stage mode: larger, higher-contrast UI for projectors (S)"
          className={cn(
            'grid size-8 place-items-center rounded-lg border bg-surface transition-colors',
            stage ? 'border-white/25 text-ink' : 'border-white/[0.08] text-ink-2 hover:text-ink',
          )}
        >
          <Presentation className="size-3.5" />
        </MagneticButton>
        <MagneticButton
          type="button"
          data-cursor="COMMANDS"
          onClick={onOpenPalette}
          aria-label="Open command palette"
          className="flex h-8 items-center gap-1 rounded-lg border border-white/[0.08] bg-surface px-2 font-mono text-[11px] text-ink-2 transition-colors hover:text-ink"
        >
          {isMac ? <Command className="size-3" /> : <span>Ctrl</span>}
          <span>K</span>
        </MagneticButton>
      </div>
    </header>
  )
}
