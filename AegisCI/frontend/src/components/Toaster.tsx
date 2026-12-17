import { AnimatePresence, motion } from 'framer-motion'
import { ExternalLink, GitPullRequest, RotateCcw, TriangleAlert } from 'lucide-react'
import { cn } from '../lib/format'
import { SPRING } from '../lib/motion'

export interface Toast {
  id: number
  tone: 'success' | 'error' | 'neutral'
  title: string
  body?: string
  link?: string
}

const ICON = { success: GitPullRequest, error: TriangleAlert, neutral: RotateCcw }

export function Toaster({ toasts, dismiss }: { toasts: Toast[]; dismiss: (id: number) => void }) {
  return (
    <div className="pointer-events-none fixed bottom-12 right-5 z-[120] flex w-[360px] max-w-[calc(100vw-2.5rem)] xl:right-[436px] 2xl:right-[476px] flex-col gap-2">
      <AnimatePresence initial={false}>
        {toasts.map((t) => {
          const Icon = ICON[t.tone]
          return (
            <motion.div
              key={t.id}
              layout
              initial={{ opacity: 0, y: 24, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, x: 40, transition: { duration: 0.2 } }}
              transition={SPRING}
              onClick={() => dismiss(t.id)}
              className="pointer-events-auto flex items-start gap-3 rounded-xl border border-white/[0.1] bg-surface-2/95 p-3.5 shadow-[0_16px_48px_-12px_rgba(0,0,0,0.7)] backdrop-blur"
              role="status"
            >
              <span
                className={cn(
                  'mt-0.5 grid size-7 shrink-0 place-items-center rounded-md',
                  t.tone === 'success' && 'bg-emerald/12 text-emerald',
                  t.tone === 'error' && 'bg-crimson/12 text-crimson',
                  t.tone === 'neutral' && 'bg-white/[0.06] text-ink-2',
                )}
              >
                <Icon className="size-3.5" />
              </span>
              <div className="min-w-0 flex-1">
                <div className="tracking-ui text-[13px] font-medium text-ink">{t.title}</div>
                {t.body && <div className="mt-0.5 text-[12px] text-ink-2">{t.body}</div>}
                {t.link && (
                  <a
                    href={t.link.startsWith('https://') ? t.link : '#'}
                    target={t.link.startsWith('https://') ? '_blank' : undefined}
                    rel="noreferrer"
                    onClick={(e) => !t.link?.startsWith('https://') && e.preventDefault()}
                    data-cursor="OPEN"
                    className="mt-1.5 inline-flex items-center gap-1 font-mono text-[11px] text-ink-2 hover:text-ink"
                  >
                    {t.link.replace(/^https:\/\//, '')} <ExternalLink className="size-3" />
                  </a>
                )}
              </div>
            </motion.div>
          )
        })}
      </AnimatePresence>
    </div>
  )
}
