export const fmtElapsed = (ms: number) => {
  const s = Math.max(0, ms) / 1000
  const m = Math.floor(s / 60)
  const rest = s - m * 60
  return `${String(m).padStart(2, '0')}:${rest.toFixed(1).padStart(4, '0')}`
}

export const fmtSecs = (ms: number) => `${(ms / 1000).toFixed(1)}s`

export const fmtMinutes = (min: number) => {
  const h = Math.floor(min / 60)
  const m = min % 60
  return h ? `${h}h ${String(m).padStart(2, '0')}m` : `${m}m`
}

export const cn = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(' ')
