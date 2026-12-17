import type { Action } from '../hooks/usePipelineSimulation'
import { DETAIL_TYPES, type DetailAction } from './liveRun'

/** Base URL of the FastAPI service. Set VITE_AEGIS_API_URL in .env.local. */
export const API_URL: string = (import.meta.env.VITE_AEGIS_API_URL as string | undefined) ?? 'http://localhost:8000'

export type LiveStatus = 'off' | 'connecting' | 'connected' | 'offline'

const ACTIONS = new Set(['start', 'stage', 'phase', 'step', 'patchReady', 'select', 'selectScenario', 'reset'])

/**
 * Subscribe to the backend's Server-Sent Events stream. Each event's `data`
 * is either a reducer action, e.g. {"type":"stage","id":"test","status":"failed"},
 * or a live-detail action (run, agentLog, logs, diagnosis, patch, pr) carrying
 * the real incident. Returns an unsubscribe function.
 */
export function connectLive(
  onAction: (a: Action) => void,
  onStatus: (s: LiveStatus) => void,
  onDetail?: (d: DetailAction) => void,
): () => void {
  onStatus('connecting')
  let opened = false
  const es = new EventSource(`${API_URL}/api/events`)
  es.onopen = () => {
    opened = true
    onStatus('connected')
  }
  es.onmessage = (e) => {
    try {
      const a = JSON.parse(e.data) as { type?: string }
      if (!a || typeof a.type !== 'string') return
      if (ACTIONS.has(a.type)) {
        if (a.type === 'start' || a.type === 'reset') onDetail?.(a as DetailAction)
        onAction(a as Action)
      } else if (DETAIL_TYPES.has(a.type)) onDetail?.(a as DetailAction)
    } catch {
      /* ignore malformed frames */
    }
  }
  es.onerror = () => {
    if (!opened) {
      es.close()
      onStatus('offline')
    } else onStatus('connecting') // EventSource retries automatically
  }
  return () => es.close()
}

const post = (path: string, body: unknown) =>
  fetch(`${API_URL}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })

export interface BackendHealth {
  status: 'ok' | 'degraded'
  mode: string
  llm_provider: string
  github_token_present: boolean
  webhook_secret_present: boolean
}

export const liveApi = {
  inject: (scenario: string, speed = 1) => post('/api/simulate', { scenario_id: scenario, speed }),
  decide: (runId: number, decision: 'approve' | 'reject') => post(`/api/runs/${runId}/approval`, { decision, actor: 'dashboard' }),
  reset: () => post('/api/simulate/reset', {}),
  health: async (): Promise<BackendHealth | null> => {
    try {
      const r = await fetch(`${API_URL}/health`)
      return r.ok ? ((await r.json()) as BackendHealth) : null
    } catch {
      return null
    }
  },
}
