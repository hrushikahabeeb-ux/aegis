import { useEffect, useRef } from 'react'

const GAP = 28
const RADIUS = 160
const PUSH = 7
const K = 0.12 // spring stiffness per frame
const DAMP = 0.74 // velocity damping → slight elastic settle

/**
 * Full-viewport canvas of `+` crosshairs. Pointer position lives in a ref and
 * the canvas is redrawn in rAF only while something is moving, so the grid
 * costs nothing when idle and never triggers a React render.
 */
export function InteractiveDotGrid() {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = canvasRef.current!
    const ctx = canvas.getContext('2d')!
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches

    let w = 0
    let h = 0
    let dpr = 1
    let cols = 0
    let bx = new Float32Array(0)
    let by = new Float32Array(0)
    let ox = new Float32Array(0)
    let oy = new Float32Array(0)
    let vx = new Float32Array(0)
    let vy = new Float32Array(0)
    let glow = new Float32Array(0)
    const mouse = { x: -9999, y: -9999 }
    let raf = 0
    let settled = false

    const resize = () => {
      dpr = Math.min(window.devicePixelRatio || 1, 2)
      w = window.innerWidth
      h = window.innerHeight
      canvas.width = Math.floor(w * dpr)
      canvas.height = Math.floor(h * dpr)
      canvas.style.width = `${w}px`
      canvas.style.height = `${h}px`
      cols = Math.ceil(w / GAP) + 1
      const rows = Math.ceil(h / GAP) + 1
      const n = cols * rows
      bx = new Float32Array(n)
      by = new Float32Array(n)
      ox = new Float32Array(n)
      oy = new Float32Array(n)
      vx = new Float32Array(n)
      vy = new Float32Array(n)
      glow = new Float32Array(n)
      const offX = (w % GAP) / 2
      const offY = (h % GAP) / 2
      for (let i = 0; i < n; i++) {
        bx[i] = offX + (i % cols) * GAP
        by[i] = offY + Math.floor(i / cols) * GAP
      }
      settled = false
      kick()
    }

    const drawCross = (x: number, y: number, s: number) => {
      ctx.moveTo(x - s, y)
      ctx.lineTo(x + s, y)
      ctx.moveTo(x, y - s)
      ctx.lineTo(x, y + s)
    }

    const frame = () => {
      raf = 0
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, w, h)

      let moving = false
      const n = bx.length
      const active: number[] = []

      // 1) physics
      for (let i = 0; i < n; i++) {
        const dx = bx[i] - mouse.x
        const dy = by[i] - mouse.y
        const d2 = dx * dx + dy * dy
        let tx = 0
        let ty = 0
        let tg = 0
        if (d2 < RADIUS * RADIUS) {
          const d = Math.sqrt(d2) || 1
          const t = 1 - d / RADIUS
          const e = t * t * (3 - 2 * t)
          tg = e
          if (!reduce) {
            tx = (dx / d) * PUSH * e
            ty = (dy / d) * PUSH * e
          }
        }
        vx[i] = (vx[i] + (tx - ox[i]) * K) * DAMP
        vy[i] = (vy[i] + (ty - oy[i]) * K) * DAMP
        ox[i] += vx[i]
        oy[i] += vy[i]
        glow[i] += (tg - glow[i]) * 0.18
        if (Math.abs(vx[i]) + Math.abs(vy[i]) > 0.01 || Math.abs(tg - glow[i]) > 0.004) moving = true
        if (glow[i] > 0.01) active.push(i)
      }

      // 2) base grid in one path
      ctx.lineWidth = 1
      ctx.strokeStyle = 'rgba(255,255,255,0.075)'
      ctx.beginPath()
      for (let i = 0; i < n; i++) {
        if (glow[i] > 0.01) continue
        drawCross(Math.round(bx[i] + ox[i]) + 0.5, Math.round(by[i] + oy[i]) + 0.5, 2.5)
      }
      ctx.stroke()

      // 3) lit points
      for (const i of active) {
        const g = glow[i]
        ctx.strokeStyle = `rgba(255,255,255,${0.075 + g * 0.5})`
        ctx.beginPath()
        drawCross(bx[i] + ox[i] + 0.5, by[i] + oy[i] + 0.5, 2.5 + g * 1.8)
        ctx.stroke()
      }

      settled = !moving
      if (!settled) raf = requestAnimationFrame(frame)
    }

    const kick = () => {
      if (!raf) raf = requestAnimationFrame(frame)
    }

    const onMove = (e: PointerEvent) => {
      mouse.x = e.clientX
      mouse.y = e.clientY
      kick()
    }
    const onLeave = () => {
      mouse.x = -9999
      mouse.y = -9999
      kick()
    }

    resize()
    window.addEventListener('resize', resize)
    window.addEventListener('pointermove', onMove, { passive: true })
    document.documentElement.addEventListener('pointerleave', onLeave)
    return () => {
      cancelAnimationFrame(raf)
      window.removeEventListener('resize', resize)
      window.removeEventListener('pointermove', onMove)
      document.documentElement.removeEventListener('pointerleave', onLeave)
    }
  }, [])

  return (
    <canvas
      ref={canvasRef}
      aria-hidden
      className="pointer-events-none fixed inset-0 z-0"
      style={{
        maskImage: 'radial-gradient(ellipse 90% 80% at 50% 40%, #000 40%, transparent 100%)',
        WebkitMaskImage: 'radial-gradient(ellipse 90% 80% at 50% 40%, #000 40%, transparent 100%)',
      }}
    />
  )
}
