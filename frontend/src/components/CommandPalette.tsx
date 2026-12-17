import { AnimatePresence, motion } from 'framer-motion'
import { CornerDownLeft, Search } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type ComponentType } from 'react'
import { cn } from '../lib/format'
import { SPRING } from '../lib/motion'

export interface Command {
  id: string
  group: string
  label: string
  hint?: string
  icon: ComponentType<{ className?: string }>
  shortcut?: string
  disabled?: boolean
  run: () => void
}

export function CommandPalette({ open, onClose, commands }: { open: boolean; onClose: () => void; commands: Command[] }) {
  const [q, setQ] = useState('')
  const [active, setActive] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)

  const filtered = useMemo(() => {
    const s = q.trim().toLowerCase()
    return commands.filter((c) => !c.disabled && (!s || `${c.group} ${c.label} ${c.hint ?? ''}`.toLowerCase().includes(s)))
  }, [q, commands])

  useEffect(() => {
    if (open) {
      setQ('')
      setActive(0)
      requestAnimationFrame(() => input.current?.focus())
    }
  }, [open])

  useEffect(() => setActive(0), [q])

  useEffect(() => {
    list.current?.querySelector(`[data-idx="${active}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [active])

  const exec = (c?: Command) => {
    if (!c) return
    onClose()
    c.run()
  }

  const groups = filtered.reduce<Record<string, Command[]>>((acc, c) => {
    ;(acc[c.group] ??= []).push(c)
    return acc
  }, {})
  let idx = -1

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-[150] flex items-start justify-center px-4 pt-[14vh]"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.15 }}
        >
          <div className="absolute inset-0 bg-obsidian/70 backdrop-blur-[2px]" onClick={onClose} />
          <motion.div
            role="dialog"
            aria-label="Command palette"
            initial={{ opacity: 0, scale: 0.97, y: -8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.98, y: -4 }}
            transition={SPRING}
            className="relative w-full max-w-[560px] overflow-hidden rounded-xl border border-white/[0.1] bg-surface shadow-[0_24px_80px_-12px_rgba(0,0,0,0.8)]"
            onKeyDown={(e) => {
              if (e.key === 'ArrowDown') {
                e.preventDefault()
                setActive((a) => Math.min(filtered.length - 1, a + 1))
              } else if (e.key === 'ArrowUp') {
                e.preventDefault()
                setActive((a) => Math.max(0, a - 1))
              } else if (e.key === 'Enter') {
                e.preventDefault()
                exec(filtered[active])
              } else if (e.key === 'Escape') {
                e.preventDefault()
                onClose()
              }
            }}
          >
            <div className="flex items-center gap-3 border-b border-white/[0.06] px-4">
              <Search className="size-4 text-ink-3" />
              <input
                ref={input}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Jump to a stage, inject a failure, inspect logs…"
                className="tracking-ui h-12 flex-1 bg-transparent text-[14px] text-ink outline-none placeholder:text-ink-3"
                aria-activedescendant={filtered[active] ? `cmd-${filtered[active].id}` : undefined}
              />
              <kbd className="rounded border border-white/[0.08] px-1.5 py-0.5 font-mono text-[10px] text-ink-3">ESC</kbd>
            </div>
            <div ref={list} role="listbox" className="max-h-[360px] overflow-y-auto p-1.5">
              {filtered.length === 0 && <div className="px-3 py-8 text-center text-[13px] text-ink-3">No matching commands</div>}
              {Object.entries(groups).map(([g, cmds]) => (
                <div key={g} className="mb-1">
                  <div className="px-2.5 pb-1 pt-2 text-[10.5px] uppercase tracking-[0.12em] text-ink-3">{g}</div>
                  {cmds.map((c) => {
                    idx++
                    const i = idx
                    const Icon = c.icon
                    const isActive = i === active
                    return (
                      <button
                        key={c.id}
                        id={`cmd-${c.id}`}
                        role="option"
                        aria-selected={isActive}
                        data-idx={i}
                        type="button"
                        onMouseMove={() => active !== i && setActive(i)}
                        onClick={() => exec(c)}
                        className={cn(
                          'relative flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left',
                          isActive ? 'text-ink' : 'text-ink-2',
                        )}
                      >
                        {isActive && (
                          <motion.span
                            layoutId="cmd-active"
                            transition={{ type: 'spring', stiffness: 500, damping: 40 }}
                            className="absolute inset-0 rounded-lg bg-white/[0.06]"
                          />
                        )}
                        <Icon className="relative size-4 shrink-0 text-ink-3" />
                        <span className="tracking-ui relative flex-1 text-[13px]">{c.label}</span>
                        {c.hint && <span className="relative font-mono text-[11px] text-ink-3">{c.hint}</span>}
                        {c.shortcut && (
                          <kbd className="relative rounded border border-white/[0.08] px-1.5 font-mono text-[10px] text-ink-3">{c.shortcut}</kbd>
                        )}
                        {isActive && <CornerDownLeft className="relative size-3.5 text-ink-3" />}
                      </button>
                    )
                  })}
                </div>
              ))}
            </div>
            <div className="flex items-center gap-4 border-t border-white/[0.06] px-4 py-2 font-mono text-[10.5px] text-ink-3">
              <span>↑↓ navigate</span>
              <span>↵ run</span>
              <span className="ml-auto">AegisCI</span>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
