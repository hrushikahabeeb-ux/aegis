import { motion, useMotionValue, useSpring, type HTMLMotionProps } from 'framer-motion'
import { forwardRef, useImperativeHandle, useRef, type PointerEvent } from 'react'
import { SPRING_CFG } from '../../lib/motion'

interface Props extends HTMLMotionProps<'button'> {
  strength?: number
  max?: number
}

/** Pulls toward the pointer (capped at `max` px) with spring resistance. */
export const MagneticButton = forwardRef<HTMLButtonElement, Props>(function MagneticButton(
  { strength = 0.3, max = 10, onPointerMove, onPointerLeave, style, children, ...rest },
  fwd,
) {
  const ref = useRef<HTMLButtonElement>(null)
  useImperativeHandle(fwd, () => ref.current!)
  const mx = useMotionValue(0)
  const my = useMotionValue(0)
  const x = useSpring(mx, SPRING_CFG)
  const y = useSpring(my, SPRING_CFG)

  const handleMove = (e: PointerEvent<HTMLButtonElement>) => {
    const r = ref.current!.getBoundingClientRect()
    const dx = (e.clientX - (r.left + r.width / 2)) * strength
    const dy = (e.clientY - (r.top + r.height / 2)) * strength
    const d = Math.hypot(dx, dy)
    const k = d > max ? max / d : 1
    mx.set(dx * k)
    my.set(dy * k)
    onPointerMove?.(e)
  }
  const handleLeave = (e: PointerEvent<HTMLButtonElement>) => {
    mx.set(0)
    my.set(0)
    onPointerLeave?.(e)
  }

  return (
    <motion.button
      ref={ref}
      onPointerMove={handleMove}
      onPointerLeave={handleLeave}
      style={{ x, y, ...style }}
      {...rest}
    >
      {children}
    </motion.button>
  )
})
