import { AnimatePresence, MotionConfig, motion } from 'framer-motion'
import {
  Bot,
  Container,
  Gauge,
  Pause,
  Play,
  Presentation,
  Radio,
  FlaskConical,
  GitCommitHorizontal,
  GitMerge,
  Hammer,
  Rocket,
  RotateCcw,
  ScrollText,
  Undo2,
  Zap,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { AgentTimeline } from './components/AgentTimeline'
import { CommandPalette, type Command } from './components/CommandPalette'
import { DiagnosisCard } from './components/DiagnosisCard'
import { DiffViewer } from './components/DiffViewer'
import { LogInspector } from './components/LogInspector'
import { PipelineGraph } from './components/PipelineGraph'
import { StatusBar } from './components/StatusBar'
import { Toaster, type Toast } from './components/Toaster'
import { TopBar } from './components/TopBar'
import { ContextCursor } from './components/fx/ContextCursor'
import { InteractiveDotGrid } from './components/fx/InteractiveDotGrid'
import { SpotlightCard, setSpotlightZoom } from './components/fx/SpotlightCard'
import { TiltCard } from './components/fx/TiltCard'
import { AGENT_STEPS, SCENARIOS, STAGES } from './data/scenarios'
import { usePipelineSimulation, type SimEvent, type SimulationApi } from './hooks/usePipelineSimulation'
import { API_URL, connectLive, liveApi, type LiveStatus } from './lib/liveBackend'
import { detailReducer, emptyDetail, overlayScenario, prLabel } from './lib/liveRun'
import type { Scenario } from './data/scenarios'
import { cn } from './lib/format'

const STEP_SHORT: Record<string, string> = {
  webhook: 'webhook',
  parse: 'observe',
  diagnose: 'diagnose',
  patch: 'patch',
  approval: 'HITL gate',
  merge: 'open PR',
  verify: 're-run',
}

const STAGE_ICONS = {
  commit: GitCommitHorizontal,
  build: Hammer,
  test: FlaskConical,
  docker: Container,
  deploy: Rocket,
}

export default function App() {
  const [toasts, setToasts] = useState<Toast[]>([])
  const [paletteOpen, setPaletteOpen] = useState(false)
  const toastId = useRef(0)

  const pushToast = useCallback((t: Omit<Toast, 'id'>) => {
    const id = ++toastId.current
    setToasts((ts) => [...ts.slice(-2), { ...t, id }])
    window.setTimeout(() => setToasts((ts) => ts.filter((x) => x.id !== id)), 5200)
  }, [])

  const notify = useCallback(
    (type: SimEvent['type'], sc: Scenario) => {
      const stage = STAGES.find((s) => s.id === sc.failingStage)!
      if (type === 'stage.failed')
        pushToast(
          sc.repo
            ? { tone: 'error', title: `${stage.label} failed · ${sc.repo}`, body: `${sc.commit.message || 'workflow_run failed'} · Aegis Agent dispatched.`, link: sc.workflowUrl }
            : { tone: 'error', title: `${stage.label} failed · exit ${sc.exitCode}`, body: 'Aegis Agent dispatched. No human paged.' },
        )
      if (type === 'run.healed')
        pushToast({
          tone: 'success',
          title: `${prLabel(sc)} Merged • Pipeline Healed`,
          body: sc.patch.title,
          link: sc.prUrl ?? `github.com/${sc.repo ?? 'org/payment-gateway-api'}/pull/${sc.patch.pr}`,
        })
      if (type === 'run.rolledback')
        pushToast(
          sc.repo
            ? { tone: 'neutral', title: 'Run closed without merging', body: 'No change was pushed to the repository.' }
            : { tone: 'neutral', title: 'Patch rejected', body: 'Production stays on the last green release (v2.14.2).' },
        )
    },
    [pushToast],
  )
  const onEvent = useCallback((e: SimEvent) => notify(e.type, e.scenario), [notify])

  const base = usePipelineSimulation({ onEvent })

  // ---- Stage mode (projector) ----
  const [stage, setStage] = useState(false)
  useEffect(() => {
    const root = document.documentElement
    const apply = () => {
      // Scale up only as far as the layout still fits (~1400×880 CSS px).
      const z = stage ? Math.min(1.35, Math.max(1, Math.min(window.innerWidth / 1400, window.innerHeight / 880))) : 1
      root.style.setProperty('--stage-zoom', String(z))
      setSpotlightZoom(z)
    }
    root.classList.toggle('stage-mode', stage)
    apply()
    window.addEventListener('resize', apply)
    return () => window.removeEventListener('resize', apply)
  }, [stage])

  // ---- Simulated vs Live backend ----
  const [mode, setMode] = useState<'sim' | 'live'>('sim')
  const [liveStatus, setLiveStatus] = useState<LiveStatus>('off')
  const [detail, dispatchDetail] = useReducer(detailReducer, undefined, emptyDetail)
  const { applyAction } = base
  useEffect(() => {
    if (mode !== 'live') {
      setLiveStatus('off')
      dispatchDetail({ type: 'reset' })
      return
    }
    return connectLive(
      applyAction,
      (st) => {
        setLiveStatus(st)
        if (st === 'connected')
          void liveApi.health().then((h) => {
            if (h)
              pushToast({
                tone: 'success',
                title: `Live backend connected · ${h.mode} mode`,
                body: `GitHub ${h.github_token_present ? 'on' : 'off'} · LLM ${h.llm_provider === 'none' ? 'off' : h.llm_provider}`,
              })
          })
        if (st === 'offline') {
          setMode('sim')
          pushToast({ tone: 'neutral', title: 'Live backend unreachable', body: `No event stream at ${API_URL}/api/events. Staying in simulation.` })
        }
      },
      dispatchDetail,
    )
  }, [mode, applyAction, pushToast])

  const live = mode === 'live' && liveStatus === 'connected'
  const sim: SimulationApi = useMemo(() => {
    if (!live) return base
    const runId = detail.runId ?? base.state.runId
    return {
      ...base,
      state: { ...base.state, runId },
      scenario: overlayScenario(base.scenario, detail),
      inject: (id) => void liveApi.inject(id ?? base.state.scenarioId, base.speed),
      approve: () => void liveApi.decide(runId, 'approve'),
      reject: () => void liveApi.decide(runId, 'reject'),
      reset: () => {
        void liveApi.reset()
        base.reset()
      },
    }
  }, [base, live, detail])
  const { state, scenario } = sim

  // Live mode: the backend drives phases, so raise the same toasts on phase changes.
  const lastPhase = useRef(state.phase)
  useEffect(() => {
    const prev = lastPhase.current
    lastPhase.current = state.phase
    if (!live || prev === state.phase) return
    if (state.phase === 'failed') notify('stage.failed', scenario)
    if (state.phase === 'healed') notify('run.healed', scenario)
    if (state.phase === 'rolledback') notify('run.rolledback', scenario)
  }, [live, state.phase, scenario, notify])


  const activeStep = AGENT_STEPS.find((s) => state.steps[s.id].status === 'active')
  const lastDone = [...AGENT_STEPS].reverse().find((s) => state.steps[s.id].status === 'done')
  const currentStepLabel = STEP_SHORT[(activeStep ?? lastDone)?.id ?? 'webhook']
  const showDiagnosis = state.steps.diagnose.status === 'done'

  // Keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPaletteOpen((o) => !o)
        return
      }
      const target = e.target as HTMLElement
      const tag = target?.tagName
      if (paletteOpen || tag === 'INPUT' || tag === 'TEXTAREA' || e.metaKey || e.ctrlKey || e.altKey) return
      if (e.key === ' ') {
        if (target?.closest?.('[data-cursor="HOLD"]')) return // Space is the keyboard hold on the approve button
        e.preventDefault()
        ;(document.activeElement as HTMLElement | null)?.blur?.()
        sim.togglePause()
        return
      }
      const sc = SCENARIOS.find((s) => String(s.index) === e.key)
      if (sc) sim.inject(sc.id)
      else if (e.key.toLowerCase() === 'r') sim.reset()
      else if (e.key.toLowerCase() === 's') setStage((v) => !v)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [paletteOpen, sim])

  const commands: Command[] = useMemo(
    () => [
      ...SCENARIOS.map((s) => ({
        id: `inject-${s.id}`,
        group: 'Simulate',
        label: `Inject: ${s.name}`,
        hint: s.short,
        icon: Zap,
        shortcut: String(s.index),
        run: () => sim.inject(s.id),
      })),
      { id: 'reset', group: 'Simulate', label: 'Reset pipeline', icon: RotateCcw, shortcut: 'R', run: sim.reset },
      { id: 'pause', group: 'Simulate', label: sim.paused ? 'Resume playback' : 'Pause playback', icon: sim.paused ? Play : Pause, shortcut: 'Space', run: sim.togglePause },
      ...[0.5, 1, 2].map((v) => ({
        id: `speed-${v}`,
        group: 'Simulate',
        label: `Playback speed ${v}×`,
        icon: Gauge,
        disabled: sim.speed === v,
        run: () => sim.setSpeed(v),
      })),
      { id: 'stage', group: 'View', label: stage ? 'Exit stage mode' : 'Enter stage mode (projector)', icon: Presentation, shortcut: 'S', run: () => setStage((v) => !v) },
      { id: 'live', group: 'View', label: mode === 'live' ? 'Switch to simulated data' : 'Connect to live backend', icon: Radio, run: () => setMode((m) => (m === 'live' ? 'sim' : 'live')) },
      {
        id: 'approve',
        group: 'Agent',
        label: `Approve & merge ${prLabel(scenario)}`,
        hint: 'skips hold',
        icon: GitMerge,
        disabled: state.phase !== 'awaiting',
        run: sim.approve,
      },
      {
        id: 'rollback',
        group: 'Agent',
        label: 'Reject patch & roll back',
        icon: Undo2,
        disabled: state.phase !== 'awaiting',
        run: sim.reject,
      },
      {
        id: 'raw',
        group: 'Agent',
        label: 'Inspect raw logs of failing stage',
        icon: ScrollText,
        disabled: state.phase === 'idle' || state.phase === 'running',
        run: () => sim.selectStage(scenario.failingStage),
      },
      ...STAGES.map((s) => ({
        id: `jump-${s.id}`,
        group: 'Jump to stage',
        label: s.label,
        hint: state.stages[s.id],
        icon: STAGE_ICONS[s.id],
        run: () => sim.selectStage(s.id),
      })),
    ],
    [sim, scenario, state.phase, state.stages, stage, mode],
  )

  const commit = scenario.commit
  const counts = {
    failed: Object.values(state.stages).filter((s) => s === 'failed').length,
  }

  return (
    <MotionConfig reducedMotion="user">
      <div className="relative">
        <InteractiveDotGrid />
        <div className="grain" />
        <div className="app-shell relative z-10 flex min-h-screen flex-col xl:h-screen">
        <TopBar
          sim={sim}
          onOpenPalette={() => setPaletteOpen(true)}
          stage={stage}
          onToggleStage={() => setStage((v) => !v)}
          mode={mode}
          liveStatus={liveStatus}
          onModeChange={setMode}
        />

        <main className="relative z-10 grid min-h-0 flex-1 grid-cols-1 gap-3 p-3 md:p-4 xl:grid-cols-[minmax(0,1fr)_400px] 2xl:grid-cols-[minmax(0,1fr)_440px]">
          {/* Left: graph + inspector + diff */}
          <section className="flex min-h-0 min-w-0 flex-col gap-3">
            <SpotlightCard className="shrink-0">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-white/[0.06] px-4 py-3">
                <span className="tracking-ui text-[13px] font-medium text-ink">Self-healing pipeline</span>
                <span className="hidden min-w-0 flex-1 items-center gap-2 font-mono text-[11.5px] text-ink-3 md:flex" title={commit.message}>
                  <span className="shrink-0 text-ink-2">{commit.sha}</span>
                  <span className="truncate">{state.phase === 'idle' ? 'last run passed in 6.1s · main is green' : commit.message}</span>
                  {state.phase !== 'idle' && <span className="shrink-0">· {commit.author}</span>}
                </span>
                <div className="ml-auto flex shrink-0 items-center gap-3 text-[11px] text-ink-3">
                  <Legend color="bg-crimson" label="Failed" active={counts.failed > 0} />
                  <Legend color="bg-amber" label="Agent" active={['agent', 'awaiting', 'failed'].includes(state.phase)} />
                  <Legend color="bg-emerald" label="Healed" active={['merging', 'rerunning', 'healed'].includes(state.phase)} />
                </div>
              </div>
              <PipelineGraph sim={sim} currentStepLabel={currentStepLabel} />
            </SpotlightCard>

            <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
              <SpotlightCard className="flex min-h-[340px] min-w-0 flex-col">
                <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-[11px]">
                  <LogInspector key={`${state.runId}-${state.selectedStage}`} sim={sim} />
                </div>
              </SpotlightCard>
              <div className="min-h-[380px] min-w-0">
                <TiltCard data-cursor="VIEW DIFF" className="flex flex-col">
                  <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-[11px]">
                    <DiffViewer sim={sim} />
                  </div>
                </TiltCard>
              </div>
            </div>
          </section>

          {/* Right: agent brain */}
          <aside className="flex min-h-0 min-w-0 flex-col gap-3">
            <SpotlightCard className="flex min-h-0 flex-1 flex-col">
              <div className="flex items-center gap-2.5 border-b border-white/[0.06] px-4 py-3">
                <span
                  className={cn(
                    'grid size-6 place-items-center rounded-md border',
                    activeStep ? 'border-amber/30 bg-amber/12 text-amber' : 'border-white/[0.08] bg-surface-2 text-ink-2',
                  )}
                >
                  <Bot className="size-3.5" />
                </span>
                <span className="tracking-ui text-[13px] font-medium text-ink">Agent Brain</span>
                <span className="font-mono text-[11px] text-ink-3">LangGraph · stateful</span>
                <AnimatePresence mode="wait">
                  {activeStep && (
                    <motion.span
                      key={activeStep.id}
                      initial={{ opacity: 0, y: 3 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: -3 }}
                      className="ml-auto rounded bg-amber/12 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-amber"
                    >
                      {STEP_SHORT[activeStep.id]}
                    </motion.span>
                  )}
                </AnimatePresence>
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto p-2">
                <AgentTimeline sim={sim} />
                <AnimatePresence>
                  {showDiagnosis && (
                    <div className="mt-3 px-1 pb-1">
                      <DiagnosisCard key={`${state.runId}-${scenario.id}`} sc={scenario} />
                    </div>
                  )}
                </AnimatePresence>
              </div>
            </SpotlightCard>
          </aside>
        </main>

        <StatusBar sim={sim} live={live} />
        <Toaster toasts={toasts} dismiss={(id) => setToasts((ts) => ts.filter((t) => t.id !== id))} />
        </div>
        <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} commands={commands} />
        <ContextCursor />
      </div>
    </MotionConfig>
  )
}

function Legend({ color, label, active }: { color: string; label: string; active: boolean }) {
  return (
    <span className={cn('flex items-center gap-1.5 transition-opacity', active ? 'opacity-100' : 'opacity-45')}>
      <span className={cn('size-1.5 rounded-full', color)} />
      {label}
    </span>
  )
}
