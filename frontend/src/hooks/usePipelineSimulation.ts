import { useCallback, useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState } from 'react'
import {
  AGENT_STEPS,
  STAGES,
  getScenario,
  type AgentStepId,
  type Scenario,
  type StageId,
} from '../data/scenarios'

/* ------------------------------------------------------------------
   Client-side state machine that mirrors the backend event stream:
   webhook → observe → diagnose → patch → HITL → merge → verify.
   Swap `run*` internals for an SSE/WebSocket subscription to the
   FastAPI service and the UI keeps working unchanged.
------------------------------------------------------------------- */

export type StageStatus = 'idle' | 'running' | 'passed' | 'failed' | 'halted' | 'rerunning' | 'healed' | 'rolledback'
export type Phase = 'idle' | 'running' | 'failed' | 'agent' | 'awaiting' | 'merging' | 'rerunning' | 'healed' | 'rolledback'
export type StepStatus = 'pending' | 'active' | 'done' | 'skipped'

export interface AgentStepState {
  status: StepStatus
  revealed: number
  latencyMs?: number
}

export interface SimState {
  phase: Phase
  scenarioId: Scenario['id']
  runId: number
  stages: Record<StageId, StageStatus>
  stageMs: Partial<Record<StageId, number>>
  steps: Record<AgentStepId, AgentStepState>
  startedAt: number | null
  endedAt: number | null
  failedAt: number | null
  healedAt: number | null
  selectedStage: StageId
  patchReady: boolean
  history: { runId: number; outcome: 'healed' | 'rolledback'; scenario: string; mttrMs: number }[]
}

export type Action =
  | { type: 'start'; scenarioId: Scenario['id']; now: number }
  | { type: 'stage'; id: StageId; status: StageStatus; ms?: number }
  | { type: 'phase'; phase: Phase; now?: number }
  | { type: 'step'; id: AgentStepId; patch: Partial<AgentStepState> }
  | { type: 'patchReady' }
  | { type: 'select'; id: StageId }
  | { type: 'selectScenario'; id: Scenario['id'] }
  | { type: 'reset' }

const idleStages = (): Record<StageId, StageStatus> =>
  Object.fromEntries(STAGES.map((s) => [s.id, 'idle'])) as Record<StageId, StageStatus>

const idleSteps = (): Record<AgentStepId, AgentStepState> =>
  Object.fromEntries(AGENT_STEPS.map((s) => [s.id, { status: 'pending', revealed: 0 }])) as Record<
    AgentStepId,
    AgentStepState
  >

const lastGreenStages = (): Record<StageId, StageStatus> =>
  Object.fromEntries(STAGES.map((s) => [s.id, 'passed'])) as Record<StageId, StageStatus>
const lastGreenMs = (): Partial<Record<StageId, number>> => Object.fromEntries(STAGES.map((s) => [s.id, s.baseMs]))

/** Boot state: the previous run (#4828) finished green, so the failure has something to break. */
const initial: SimState = {
  phase: 'idle',
  scenarioId: 'unit-test',
  runId: 4829,
  stages: lastGreenStages(),
  stageMs: lastGreenMs(),
  steps: idleSteps(),
  startedAt: null,
  endedAt: null,
  failedAt: null,
  healedAt: null,
  selectedStage: 'commit',
  patchReady: false,
  history: [],
}

function reducer(state: SimState, a: Action): SimState {
  switch (a.type) {
    case 'start':
      return {
        ...initial,
        stages: idleStages(),
        stageMs: {},
        history: state.history,
        runId: state.phase === 'idle' ? state.runId : state.runId + 1,
        scenarioId: a.scenarioId,
        phase: 'running',
        startedAt: a.now,
        selectedStage: 'commit',
      }
    case 'stage':
      return {
        ...state,
        stages: { ...state.stages, [a.id]: a.status },
        stageMs: a.ms != null ? { ...state.stageMs, [a.id]: a.ms } : state.stageMs,
        selectedStage: a.status === 'running' || a.status === 'failed' || a.status === 'rerunning' ? a.id : state.selectedStage,
      }
    case 'phase': {
      const next: SimState = { ...state, phase: a.phase }
      if (a.phase === 'failed') next.failedAt = a.now ?? Date.now()
      if (a.phase === 'healed' || a.phase === 'rolledback') {
        next.endedAt = a.now ?? Date.now()
        if (a.phase === 'healed') next.healedAt = next.endedAt
        const sc = getScenario(state.scenarioId)
        next.history = [
          {
            runId: state.runId,
            outcome: a.phase,
            scenario: sc.name,
            mttrMs: next.endedAt - (state.failedAt ?? next.endedAt),
          },
          ...state.history,
        ].slice(0, 6)
      }
      return next
    }
    case 'step':
      return { ...state, steps: { ...state.steps, [a.id]: { ...state.steps[a.id], ...a.patch } } }
    case 'patchReady':
      return { ...state, patchReady: true }
    case 'select':
      return { ...state, selectedStage: a.id }
    case 'selectScenario':
      return { ...state, scenarioId: a.id }
    case 'reset':
      return { ...initial, history: state.history, scenarioId: state.scenarioId, runId: state.runId + (state.phase === 'idle' ? 0 : 1) }
  }
}

class Cancelled extends Error {}

export interface SimulationApi {
  state: SimState
  scenario: Scenario
  inject: (id?: Scenario['id']) => void
  approve: () => void
  reject: () => void
  reset: () => void
  selectStage: (id: StageId) => void
  selectScenario: (id: Scenario['id']) => void
  speed: number
  setSpeed: (v: number) => void
  paused: boolean
  togglePause: () => void
  applyAction: (a: Action) => void
}

export function usePipelineSimulation(opts?: { onEvent?: (e: SimEvent) => void }): SimulationApi {
  const [state, dispatch] = useReducer(reducer, initial)
  const token = useRef(0)
  const timers = useRef(new Set<number>())
  const stateRef = useRef(state)
  const onEvent = useRef(opts?.onEvent)
  useLayoutEffect(() => {
    stateRef.current = state
    onEvent.current = opts?.onEvent
  })

  const cancelAll = useCallback(() => {
    token.current++
    timers.current.forEach((t) => window.clearTimeout(t))
    timers.current.clear()
  }, [])

  useEffect(() => cancelAll, [cancelAll])

  const [speed, setSpeedState] = useState(1)
  const [paused, setPaused] = useState(false)
  const speedRef = useRef(1)
  const pausedRef = useRef(false)
  const setSpeed = useCallback((v: number) => {
    speedRef.current = v
    setSpeedState(v)
  }, [])
  const togglePause = useCallback(() => {
    pausedRef.current = !pausedRef.current
    setPaused(pausedRef.current)
  }, [])

  /** Sleep on a virtual clock: honours playback speed and pause. */
  const sleeper = useCallback((tk: number) => {
    return (ms: number) =>
      new Promise<void>((resolve, reject) => {
        let left = ms
        let last = performance.now()
        const tick = () => {
          const now = performance.now()
          if (!pausedRef.current) left -= (now - last) * speedRef.current
          last = now
          if (token.current !== tk) return reject(new Cancelled())
          if (left <= 0) return resolve()
          const id = window.setTimeout(() => {
            timers.current.delete(id)
            tick()
          }, Math.min(50, Math.max(4, left / speedRef.current)))
          timers.current.add(id)
        }
        tick()
      })
  }, [])

  const streamStep = useCallback(
    async (sleep: (ms: number) => Promise<void>, sc: Scenario, id: Exclude<AgentStepId, 'approval'>) => {
      const logs = sc.agentLogs[id]
      const total = sc.agentLatencyMs[id]
      const per = total / (logs.length + 1)
      dispatch({ type: 'step', id, patch: { status: 'active', revealed: 0 } })
      for (let i = 1; i <= logs.length; i++) {
        await sleep(per)
        dispatch({ type: 'step', id, patch: { revealed: i } })
      }
      await sleep(per)
      dispatch({ type: 'step', id, patch: { status: 'done', latencyMs: total } })
    },
    [],
  )

  const inject = useCallback(
    (id?: Scenario['id']) => {
      cancelAll()
      const tk = token.current
      const sleep = sleeper(tk)
      const sc = getScenario(id ?? stateRef.current.scenarioId)
      dispatch({ type: 'start', scenarioId: sc.id, now: Date.now() })
      onEvent.current?.({ type: 'run.started', scenario: sc })

      const run = async () => {
        const failIdx = STAGES.findIndex((s) => s.id === sc.failingStage)
        for (let i = 0; i < STAGES.length; i++) {
          const st = STAGES[i]
          dispatch({ type: 'stage', id: st.id, status: 'running' })
          await sleep(i === failIdx ? st.baseMs + 500 : st.baseMs)
          if (i === failIdx) {
            dispatch({ type: 'stage', id: st.id, status: 'failed', ms: st.baseMs + 500 })
            STAGES.slice(i + 1).forEach((d) => dispatch({ type: 'stage', id: d.id, status: 'halted' }))
            dispatch({ type: 'phase', phase: 'failed', now: Date.now() })
            onEvent.current?.({ type: 'stage.failed', scenario: sc })
            break
          }
          dispatch({ type: 'stage', id: st.id, status: 'passed', ms: st.baseMs })
        }
        await sleep(700)
        dispatch({ type: 'phase', phase: 'agent' })
        for (const step of ['webhook', 'parse', 'diagnose', 'patch'] as const) {
          await streamStep(sleep, sc, step)
          if (step === 'patch') dispatch({ type: 'patchReady' })
        }
        dispatch({ type: 'step', id: 'approval', patch: { status: 'active' } })
        dispatch({ type: 'phase', phase: 'awaiting' })
        onEvent.current?.({ type: 'approval.requested', scenario: sc })
      }
      run().catch((e) => {
        if (!(e instanceof Cancelled)) throw e
      })
    },
    [cancelAll, sleeper, streamStep],
  )

  const approve = useCallback(() => {
    if (stateRef.current.phase !== 'awaiting') return
    const tk = token.current
    const sleep = sleeper(tk)
    const sc = getScenario(stateRef.current.scenarioId)
    const failIdx = STAGES.findIndex((s) => s.id === sc.failingStage)

    const run = async () => {
      dispatch({ type: 'step', id: 'approval', patch: { status: 'done' } })
      dispatch({ type: 'phase', phase: 'merging' })
      await streamStep(sleep, sc, 'merge')
      onEvent.current?.({ type: 'pr.merged', scenario: sc })
      dispatch({ type: 'phase', phase: 'rerunning' })
      dispatch({ type: 'step', id: 'verify', patch: { status: 'active', revealed: 0 } })
      for (let i = failIdx; i < STAGES.length; i++) {
        const st = STAGES[i]
        dispatch({ type: 'stage', id: st.id, status: 'rerunning' })
        await sleep(st.baseMs)
        dispatch({ type: 'stage', id: st.id, status: 'healed', ms: st.baseMs })
        const logs = sc.agentLogs.verify.length
        dispatch({
          type: 'step',
          id: 'verify',
          patch: { revealed: Math.min(logs, Math.ceil(((i - failIdx + 1) / (STAGES.length - failIdx)) * logs)) },
        })
      }
      dispatch({ type: 'step', id: 'verify', patch: { status: 'done', latencyMs: sc.agentLatencyMs.verify } })
      await sleep(250)
      dispatch({ type: 'phase', phase: 'healed', now: Date.now() })
      onEvent.current?.({ type: 'run.healed', scenario: sc })
    }
    run().catch((e) => {
      if (!(e instanceof Cancelled)) throw e
    })
  }, [sleeper, streamStep])

  const reject = useCallback(() => {
    if (stateRef.current.phase !== 'awaiting') return
    const sc = getScenario(stateRef.current.scenarioId)
    cancelAll()
    dispatch({ type: 'step', id: 'approval', patch: { status: 'skipped' } })
    dispatch({ type: 'step', id: 'merge', patch: { status: 'skipped' } })
    dispatch({ type: 'step', id: 'verify', patch: { status: 'skipped' } })
    STAGES.forEach((s) => {
      const st = stateRef.current.stages[s.id]
      if (st === 'failed' || st === 'halted') dispatch({ type: 'stage', id: s.id, status: 'rolledback' })
    })
    dispatch({ type: 'phase', phase: 'rolledback', now: Date.now() })
    onEvent.current?.({ type: 'run.rolledback', scenario: sc })
  }, [cancelAll])

  const reset = useCallback(() => {
    cancelAll()
    pausedRef.current = false
    setPaused(false)
    dispatch({ type: 'reset' })
  }, [cancelAll])

  /** Live mode: apply an action streamed from the FastAPI backend (SSE). */
  const applyAction = useCallback(
    (a: Action) => {
      if (a.type === 'start') cancelAll()
      dispatch(a)
    },
    [cancelAll],
  )

  const selectStage = useCallback((id: StageId) => dispatch({ type: 'select', id }), [])
  const selectScenario = useCallback((id: Scenario['id']) => dispatch({ type: 'selectScenario', id }), [])

  const scenario = useMemo(() => getScenario(state.scenarioId), [state.scenarioId])

  return {
    state,
    scenario,
    inject,
    approve,
    reject,
    reset,
    selectStage,
    selectScenario,
    speed,
    setSpeed,
    paused,
    togglePause,
    applyAction,
  }
}

export type SimEvent =
  | { type: 'run.started'; scenario: Scenario }
  | { type: 'stage.failed'; scenario: Scenario }
  | { type: 'approval.requested'; scenario: Scenario }
  | { type: 'pr.merged'; scenario: Scenario }
  | { type: 'run.healed'; scenario: Scenario }
  | { type: 'run.rolledback'; scenario: Scenario }
