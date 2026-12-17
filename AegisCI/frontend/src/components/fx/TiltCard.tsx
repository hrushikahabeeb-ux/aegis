import { motion, useMotionTemplate, useMotionValue, useSpring, useTransform } from 'framer-motion'
import { useRef, type PointerEvent, type ReactNode } from 'react'
import { SPRING_CFG } from '../../lib/motion'
import { cn } from '../../lib/format'
import { useSpotlight } from './SpotlightCard'

const MAX = 6

/** Subtle 3D perspective (±6°) with a faint diagonal sheen moving inversely. */
export function TiltCard({ className, children, ...rest }: { className?: string; children: ReactNode } & Record<`data-${string}`, string>) {
  const ref = useRef<HTMLDivElement>(null)
  useSpotlight(ref)
  const px = useMotionValue(0)
  const py = useMotionValue(0)
  const hover = useMotionValue(0)
  const rx = useSpring(useTransform(py, [-0.5, 0.5], [MAX, -MAX]), SPRING_CFG)
  const ry = useSpring(useTransform(px, [-0.5, 0.5], [-MAX, MAX]), SPRING_CFG)
  const gx = useSpring(useTransform(px, [-0.5, 0.5], [70, 30]), SPRING_CFG)
  const glareOpacity = useSpring(hover, SPRING_CFG)
  const g0 = useTransform(gx, (v) => v - 28)
  const g1 = useTransform(gx, (v) => v + 28)
  const glare = useMotionTemplate`linear-gradient(115deg, transparent ${g0}%, rgba(255,255,255,0.05) ${gx}%, transparent ${g1}%)`

  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    if (e.pointerType !== 'mouse') return
    const r = ref.current!.getBoundingClientRect()
    px.set((e.clientX - r.left) / r.width - 0.5)
    py.set((e.clientY - r.top) / r.height - 0.5)
    hover.set(1)
  }
  const onLeave = () => {
    px.set(0)
    py.set(0)
    hover.set(0)
  }

  return (
    <div style={{ perspective: 1400 }} className="h-full min-h-0">
      <motion.div
        ref={ref}
        onPointerMove={onMove}
        onPointerLeave={onLeave}
        style={{ rotateX: rx, rotateY: ry, transformStyle: 'preserve-3d' }}
        className={cn('spotlight relative h-full rounded-xl', className)}
        {...rest}
      >
        {children}
        <motion.div
          aria-hidden
          className="pointer-events-none absolute inset-0 z-[3] rounded-[inherit]"
          style={{ backgroundImage: glare, opacity: glareOpacity }}
        />
      </motion.div>
    </div>
  )
}
