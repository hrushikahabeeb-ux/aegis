import { useEffect, useRef, type HTMLAttributes, type RefObject } from 'react'
import { cn } from '../../lib/format'

/* One shared pointer listener updates --x/--y on every registered card in a
   single rAF. Because coordinates are relative to each card, the light bleeds
   seamlessly across adjacent cards' borders. Zero React renders. */
const cards = new Set<HTMLElement>()
let px = -9999
let py = -9999
let raf = 0
let installed = false
let zoom = 1

const flush = () => {
  raf = 0
  cards.forEach((el) => {
    const r = el.getBoundingClientRect()
    el.style.setProperty('--x', `${(px - r.left) / zoom}px`)
    el.style.setProperty('--y', `${(py - r.top) / zoom}px`)
  })
}
const schedule = () => {
  if (!raf) raf = requestAnimationFrame(flush)
}
/** CSS `zoom` on an ancestor scales local px; keep the light under the pointer. */
export const setSpotlightZoom = (z: number) => {
  zoom = z
  schedule()
}
const install = () => {
  if (installed) return
  installed = true
  window.addEventListener(
    'pointermove',
    (e) => {
      px = e.clientX
      py = e.clientY
      schedule()
    },
    { passive: true },
  )
  window.addEventListener('scroll', schedule, { passive: true, capture: true })
  document.documentElement.addEventListener('pointerleave', () => {
    px = -9999
    py = -9999
    schedule()
  })
}

export function useSpotlight<T extends HTMLElement>(ref: RefObject<T | null>) {
  useEffect(() => {
    const el = ref.current
    if (!el) return
    install()
    cards.add(el)
    schedule()
    return () => {
      cards.delete(el)
    }
  }, [ref])
}

export function SpotlightCard({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  const ref = useRef<HTMLDivElement>(null)
  useSpotlight(ref)
  return (
    <div ref={ref} className={cn('spotlight rounded-xl', className)} {...rest}>
      {children}
    </div>
  )
}
