import { AnimatePresence, motion, useMotionValue, useSpring } from 'framer-motion'
import { useEffect, useRef, useState } from 'react'

type Mode = { kind: 'dot' } | { kind: 'label'; label: string } | { kind: 'native' }

/**
 * 8px trailing reticle that morphs into a mono micro-pill over elements with
 * `data-cursor="LABEL"`, and fades out over `[data-cursor-native]` regions
 * (code blocks, scrollable logs) so the system text cursor takes over.
 * Position is motion values only. State changes only when the mode changes.
 */
export function ContextCursor() {
  const x = useMotionValue(-100)
  const y = useMotionValue(-100)
  const sx = useSpring(x, { stiffness: 520, damping: 40, mass: 0.6 })
  const sy = useSpring(y, { stiffness: 520, damping: 40, mass: 0.6 })
  const [mode, setMode] = useState<Mode>({ kind: 'dot' })
  const [visible, setVisible] = useState(false)
  const [pressed, setPressed] = useState(false)
  const [enabled, setEnabled] = useState(false)
  const modeKey = useRef('dot')

  useEffect(() => {
    const fine = window.matchMedia('(pointer: fine)').matches
    if (!fine) return
    setEnabled(true)
    document.documentElement.classList.add('has-context-cursor')

    const onMove = (e: PointerEvent) => {
      if (e.pointerType !== 'mouse') return
      x.set(e.clientX)
      y.set(e.clientY)
      const t = e.target as Element | null
      const native = t?.closest?.('[data-cursor-native], input, textarea')
      const tagged = t?.closest?.('[data-cursor]') as HTMLElement | null
      let next: Mode
      if (native) next = { kind: 'native' }
      else if (tagged?.dataset.cursor) next = { kind: 'label', label: tagged.dataset.cursor }
      else next = { kind: 'dot' }
      const key = next.kind === 'label' ? `l:${next.label}` : next.kind
      if (key !== modeKey.current) {
        modeKey.current = key
        setMode(next)
      }
      setVisible((v) => v || true)
    }
    const onDown = () => setPressed(true)
    const onUp = () => setPressed(false)
    const onLeave = () => setVisible(false)
    const onEnter = () => setVisible(true)

    window.addEventListener('pointermove', onMove, { passive: true })
    window.addEventListener('pointerdown', onDown)
    window.addEventListener('pointerup', onUp)
    document.documentElement.addEventListener('pointerleave', onLeave)
    document.documentElement.addEventListener('pointerenter', onEnter)
    return () => {
      document.documentElement.classList.remove('has-context-cursor')
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerdown', onDown)
      window.removeEventListener('pointerup', onUp)
      document.documentElement.removeEventListener('pointerleave', onLeave)
      document.documentElement.removeEventListener('pointerenter', onEnter)
    }
  }, [x, y])

  if (!enabled) return null
  const hidden = !visible || mode.kind === 'native'

  return (
    <motion.div
      aria-hidden
      className="pointer-events-none fixed left-0 top-0 z-[200]"
      style={{ x: sx, y: sy }}
    >
      <motion.div
        className="flex -translate-x-1/2 -translate-y-1/2 items-center justify-center"
        animate={{ opacity: hidden ? 0 : 1, scale: pressed ? 0.85 : 1 }}
        transition={{ type: 'spring', stiffness: 400, damping: 30 }}
      >
        <motion.div
          layout
          transition={{ type: 'spring', stiffness: 260, damping: 24, mass: 0.8 }}
          className="flex items-center justify-center overflow-hidden bg-ink text-obsidian"
          style={{
            borderRadius: 999,
            boxShadow: '0 0 0 1px rgba(9,9,11,0.6)',
            width: mode.kind === 'label' ? 'auto' : 8,
            height: mode.kind === 'label' ? 22 : 8,
            paddingLeft: mode.kind === 'label' ? 9 : 0,
            paddingRight: mode.kind === 'label' ? 9 : 0,
          }}
        >
          <AnimatePresence mode="popLayout" initial={false}>
            {mode.kind === 'label' && (
              <motion.span
                key={mode.label}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16 }}
                className="whitespace-nowrap font-mono text-[10px] font-semibold uppercase leading-none tracking-[0.08em]"
              >
                {mode.label}
              </motion.span>
            )}
          </AnimatePresence>
        </motion.div>
      </motion.div>
    </motion.div>
  )
}
