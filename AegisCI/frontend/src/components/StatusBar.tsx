import type { ReactNode } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Pause, Play, Webhook } from 'lucide-react'
import type { SimulationApi } from '../hooks/usePipelineSimulation'
import { cn, fmtElapsed, fmtMinutes } from '../lib/format'

export function StatusBar({ sim, live }: { sim: SimulationApi; live: boolean }) {
  const { state, scenario } = sim
  const healed = state.phase === 'healed' && state.failedAt && state.healedAt
  const mttr = healed ? state.healedAt! - state.failedAt! : 0
  const healedCount = state.history.filter((h) => h.outcome === 'healed').length

  return (
    <footer className="relative z-20 flex h-9 shrink-0 items-center gap-4 border-t border-white/[0.06] bg-obsidian/85 px-4 font-mono text-[11px] text-ink-3 backdrop-blur-md md:px-5">
      <span className="flex items-center gap-1.5">
        <span className="size-1.5 rounded-full bg-emerald" />
        <Webhook className="size-3" />
        <span className="hidden sm:inline">POST /api/webhooks/github</span>
        <span className="text-ink-2">{live ? 'live' : 'simulated'}</span>
      </span>
      <span className="hidden 2xl:inline">FastAPI · LangGraph 7 nodes · HITL-gated merges</span>

      <div className="flex flex-1 justify-center">
        <AnimatePresence mode="wait">
          {healed ? (
            <motion.span
              key="mttr"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className="flex items-center gap-2"
            >
              <span className="text-ink-3">MTTR</span>
              <span className="text-emerald">{fmtElapsed(mttr)}</span>
              <span className="text-ink-3">vs manual median</span>
              <span className="text-ink-2 line-through decoration-crimson/60">{fmtMinutes(scenario.manualMttrMin)}</span>
            </motion.span>
          ) : (
            <motion.span key="hint" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="hidden lg:inline">
              {healedCount > 0 ? `${healedCount} incident${healedCount > 1 ? 's' : ''} auto-healed this session` : 'Human approval required for every merge to main'}
            </motion.span>
          )}
        </AnimatePresence>
      </div>

      <span className="flex items-center gap-3">
        <span className="flex items-center gap-1">
          <button
            type="button"
            onClick={sim.togglePause}
            aria-label={sim.paused ? 'Resume' : 'Pause'}
            data-cursor={sim.paused ? 'RESUME' : 'PAUSE'}
            className={cn('grid size-5 place-items-center rounded hover:bg-white/[0.06]', sim.paused ? 'text-amber' : 'text-ink-2')}
          >
            {sim.paused ? <Play className="size-3" /> : <Pause className="size-3" />}
          </button>
          <span className="flex rounded border border-white/[0.08] p-px" role="radiogroup" aria-label="Playback speed">
            {[0.5, 1, 2].map((v) => (
              <button
                key={v}
                type="button"
                role="radio"
                aria-checked={sim.speed === v}
                onClick={() => sim.setSpeed(v)}
                className={cn('rounded-[3px] px-1.5 text-[10.5px]', sim.speed === v ? 'bg-white/[0.1] text-ink' : 'text-ink-3 hover:text-ink-2')}
              >
                {v}×
              </button>
            ))}
          </span>
        </span>
        <span className="hidden items-center gap-3 xl:flex">
          <span><Kbd>Space</Kbd> pause</span>
          <span><Kbd>1</Kbd> <Kbd>2</Kbd> <Kbd>3</Kbd> inject</span>
          <span><Kbd>S</Kbd> stage</span>
          <span><Kbd>⌘K</Kbd></span>
        </span>
      </span>
    </footer>
  )
}

function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="rounded border border-white/[0.08] px-1 text-[10px] text-ink-2">{children}</kbd>
}
