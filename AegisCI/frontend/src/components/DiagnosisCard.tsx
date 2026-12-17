import { motion } from 'framer-motion'
import { Crosshair } from 'lucide-react'
import type { Scenario } from '../data/scenarios'
import { SPRING } from '../lib/motion'
import { TiltCard } from './fx/TiltCard'

export function DiagnosisCard({ sc }: { sc: Scenario }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: 8 }}
      transition={SPRING}
    >
      <TiltCard className="p-4" data-cursor="INSPECT">
        <div className="mb-2.5 flex items-center gap-2">
          <Crosshair className="size-3.5 text-amber" />
          <span className="text-[11px] uppercase tracking-[0.12em] text-ink-3">Root-cause diagnosis</span>
          <span className="ml-auto font-mono text-[11px] text-ink-2">{sc.confidence}% conf.</span>
        </div>
        <h3 className="tracking-ui text-[15px] font-semibold text-ink">{sc.diagnosis.title}</h3>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-ink-2">{sc.diagnosis.summary}</p>
        <div className="mt-3 inline-flex items-center gap-1.5 rounded-md border border-crimson/25 bg-crimson/[0.08] px-2 py-1 font-mono text-[11px] text-red-300">
          {sc.diagnosis.rootCause}
        </div>
        <dl className="mt-3 divide-y divide-white/[0.06] overflow-hidden rounded-lg border border-white/[0.06]">
          {sc.diagnosis.evidence.map((e) => (
            <div key={e.label} className="flex items-center justify-between gap-3 px-2.5 py-1.5">
              <dt className="text-[11px] text-ink-3">{e.label}</dt>
              <dd className="truncate font-mono text-[11.5px] text-ink">{e.value}</dd>
            </div>
          ))}
        </dl>
        <div className="mt-3 border-t border-white/[0.06] pt-3">
          <div className="mb-1.5 flex items-center justify-between text-[11px]">
            <span className="text-ink-3">Risk score</span>
            <span className="font-mono text-ink-2">
              {sc.risk.score}/100 · {sc.risk.level}
            </span>
          </div>
          <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1">
            {sc.risk.factors.map((f) => (
              <div key={f.label} className="flex justify-between text-[11px]">
                <span className="text-ink-3">{f.label}</span>
                <span className="font-mono text-ink-2">{f.value}</span>
              </div>
            ))}
          </div>
        </div>
      </TiltCard>
    </motion.div>
  )
}
