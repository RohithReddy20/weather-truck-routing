/**
 * Renders "via I-80 E / I-90 E" as miniature highway shields: Interstates get the
 * blue/red shield, US routes the white outline shield, anything else plain text.
 */
interface Props {
  name: string
  size?: number
}

type Token = { kind: 'interstate' | 'us' | 'state' | 'text'; number?: string; dir?: string; text: string }

function tokenize(name: string): Token[] {
  const body = name.replace(/^via\s+/i, '')
  return body.split(/\s*\/\s*/).map((part) => {
    const m = part.match(/^(I|US|[A-Z]{2})-(\d+[A-Z]?)(?:\s+([NSEW]))?$/)
    if (!m) return { kind: 'text', text: part }
    const kind = m[1] === 'I' ? 'interstate' : m[1] === 'US' ? 'us' : 'state'
    return { kind, number: m[2], dir: m[3], text: part }
  })
}

function Interstate({ n, size }: { n: string; size: number }) {
  const w = n.length > 2 ? size * 1.25 : size
  return (
    <svg width={w} height={size} viewBox={`0 0 ${n.length > 2 ? 30 : 24} 24`} aria-hidden className="shrink-0">
      <path
        d={n.length > 2 ? 'M2 2h26c1 7 .5 14-13 20C1.5 16 1 9 2 2z' : 'M2 2h20c1 7 .5 14-10 20C1.5 16 1 9 2 2z'}
        fill="#1D4F91"
        stroke="#fff"
        strokeWidth="1.3"
      />
      <path d={n.length > 2 ? 'M2.6 2.6h24.8l.1 4H2.5z' : 'M2.6 2.6h18.8l.1 4H2.5z'} fill="#C8102E" />
      <text
        x={n.length > 2 ? 15 : 12}
        y="16.4"
        textAnchor="middle"
        fontFamily="Overpass, sans-serif"
        fontWeight="800"
        fontSize={n.length > 2 ? 9 : 10.5}
        fill="#fff"
      >
        {n}
      </text>
    </svg>
  )
}

function UsRoute({ n, size }: { n: string; size: number }) {
  return (
    <svg
      width={n.length > 2 ? size * 1.2 : size}
      height={size}
      viewBox={`0 0 ${n.length > 2 ? 29 : 24} 24`}
      aria-hidden
      className="shrink-0"
    >
      <path
        d={
          n.length > 2
            ? 'M2 3c4 0 5-1.5 6-1.5h13c1 0 2 1.5 6 1.5 0 8-1 14-12.5 19C3 17 2 11 2 3z'
            : 'M2 3c3 0 4-1.5 5-1.5h10c1 0 2 1.5 5 1.5 0 8-1 14-10 19C3 17 2 11 2 3z'
        }
        fill="#fff"
        stroke="#16202B"
        strokeWidth="1.5"
      />
      <text
        x={n.length > 2 ? 14.5 : 12}
        y="16"
        textAnchor="middle"
        fontFamily="Overpass, sans-serif"
        fontWeight="800"
        fontSize={n.length > 2 ? 9 : 10.5}
        fill="#16202B"
      >
        {n}
      </text>
    </svg>
  )
}

export function RouteShields({ name, size = 20 }: Props) {
  const tokens = tokenize(name)
  return (
    <span className="inline-flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1" aria-label={name}>
      <span className="text-[13px] text-ink-3">via</span>
      {tokens.map((t, i) => (
        <span key={i} className="inline-flex items-center gap-1">
          {t.kind === 'interstate' && <Interstate n={t.number!} size={size} />}
          {t.kind === 'us' && <UsRoute n={t.number!} size={size} />}
          {t.kind === 'state' && (
            <span className="rounded-[4px] border border-ink px-1 text-[11px] leading-[16px] font-extrabold">
              {t.text.replace(/\s+[NSEW]$/, '')}
            </span>
          )}
          {t.kind === 'text' ? (
            <span className="truncate text-[14px] font-semibold">{t.text}</span>
          ) : (
            t.dir && <span className="text-[13px] font-bold text-ink-2">{t.dir}</span>
          )}
        </span>
      ))}
    </span>
  )
}
