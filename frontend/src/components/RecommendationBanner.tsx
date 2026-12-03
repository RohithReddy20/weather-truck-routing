import { CircleCheck, OctagonAlert } from 'lucide-react'
import type { AnalyzeResponse } from '../types/api'

export function RecommendationBanner({ result }: { result: AnalyzeResponse }) {
  const best = result.routes[0]
  if (result.no_travel_advisory) {
    return (
      <section role="alert" className="rounded-lg bg-[#7f1d1d] p-4 text-white">
        <div className="flex items-center gap-2 text-[16px] font-extrabold">
          <OctagonAlert className="size-5 shrink-0" aria-hidden />
          No-travel advisory
        </div>
        <p className="mt-1.5 text-[14px] leading-snug text-white/90">{result.advisory_message}</p>
        <p className="mt-2 border-t border-white/20 pt-2 text-[13px] leading-snug text-white/80">{result.recommendation_reason}</p>
      </section>
    )
  }
  return (
    <section className="rounded-lg border border-sign/25 bg-sign-tint p-4">
      <div className="flex items-center gap-2 text-[15px] font-extrabold text-sign">
        <CircleCheck className="size-5 shrink-0" aria-hidden />
        Take {best.label}
      </div>
      <p className="mt-1.5 text-[14px] leading-snug text-ink">{result.recommendation_reason}</p>
    </section>
  )
}
