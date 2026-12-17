import type { Transition } from 'framer-motion'

/** Heavy, tactile, precise. Never cartoonishly bouncy. */
export const SPRING = { type: 'spring', stiffness: 260, damping: 24, mass: 0.8 } as const satisfies Transition
export const SPRING_SOFT = { type: 'spring', stiffness: 180, damping: 26, mass: 0.9 } as const satisfies Transition
export const SPRING_CFG = { stiffness: 260, damping: 24, mass: 0.8 }
export const EASE_OUT = [0.22, 1, 0.36, 1] as const
