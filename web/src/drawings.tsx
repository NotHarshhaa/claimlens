// The two drawings: a site plan of the sample collision (sign-in) and the case timeline drawn as a dimensioned plan.
import type { CSSProperties } from 'react'
import type { TimelineItem } from './api'
import { EpiBadge, Status, fmtTime } from './ui'

export function LensMark({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 26 26" aria-hidden="true" className="lens">
      <circle cx="13" cy="13" r="8.5" fill="none" stroke="currentColor" strokeWidth="2" />
      <path d="M13 0v7M13 19v7M0 13h7M19 13h7" stroke="currentColor" strokeWidth="2" />
      <circle cx="13" cy="13" r="3.4" className="lens-dot" />
    </svg>
  )
}

/** Site plan of the sample claim. Every label is a fact from the sample case; nothing is measured, so it says "not to scale". */
export function CollisionPlan() {
  return (
    <svg viewBox="0 0 640 470" className="site-plan" role="img" preserveAspectRatio="xMidYMid slice"
      aria-label="Site plan: a white van has hit the rear of a stationary blue car on Mill Rd, at the junction with Station St">
      <defs>
        <pattern id="hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="7" stroke="#0a1217" strokeWidth="0.9" opacity="0.34" />
        </pattern>
      </defs>
      {/* buildings */}
      <g fill="url(#hatch)" stroke="#0a1217" strokeWidth="1.6">
        <path d="M-10 -10H170V96H96V140H-10Z" /><path d="M204 -10H400V92H300V140H204Z" /><path d="M566 -10H660V140H566Z" />
        <path d="M-10 350H120V480H-10Z" /><path d="M156 350H290V392H400V480H156Z" /><path d="M566 350H660V480H566Z" />
      </g>
      {/* pavement edge, then kerb */}
      <g fill="none" stroke="#0a1217">
        <g strokeWidth="0.8" opacity="0.5"><path d="M-10 158H424V-10M542 -10V158H660M-10 332H424V480M542 480V332H660" /></g>
        <g strokeWidth="2.4" className="draw">
          <path pathLength="1" d="M-10 176H426Q442 176 442 160V-10" /><path pathLength="1" d="M660 176H540Q524 176 524 160V-10" />
          <path pathLength="1" d="M-10 314H426Q442 314 442 330V480" /><path pathLength="1" d="M660 314H540Q524 314 524 330V480" />
        </g>
        <path d="M-10 245H418M548 245H660M483 -10V160M483 330V480" strokeWidth="1.4" strokeDasharray="16 11" />
        <path d="M430 180V242M536 248V310" strokeWidth="3" strokeDasharray="9 5" />
      </g>
      {/* trees */}
      <g fill="none" stroke="#0a1217" strokeWidth="1">
        {[[356, 118], [392, 118], [598, 366], [318, 362]].map(([x, y]) => (
          <g key={`${x}-${y}`}><circle cx={x} cy={y} r="13" /><path d={`M${x - 5} ${y}h10M${x} ${y - 5}v10`} /></g>))}
      </g>
      {/* skid marks and van */}
      <path d="M-10 191H124M-10 227H124" stroke="#0a1217" strokeWidth="2.6" opacity="0.3" />
      <g className="van" stroke="#0a1217" strokeWidth="2" fill="#fff">
        <rect x="126" y="184" width="160" height="51" rx="7" />
        <path d="M238 186V233M252 190Q262 209 252 229M126 209H238" fill="none" strokeWidth="1.4" />
        <path d="M262 184l5-7M262 235l5 7" />
      </g>
      {/* stationary car */}
      <g className="car" stroke="#0a1217" strokeWidth="2" fill="#24476b">
        <rect x="288" y="188" width="116" height="43" rx="13" />
        <path d="M316 194Q308 209 316 225L330 221V198ZM366 194Q376 209 366 225L350 221V198Z" fill="#dceaf8" strokeWidth="1.4" />
        <path d="M330 198H350M330 221H350" fill="none" stroke="#fff" strokeWidth="1.2" />
      </g>
      {/* point of impact */}
      <g className="impact">
        <circle cx="287" cy="209" r="27" fill="#cdfe00" opacity="0.6" />
        <circle cx="287" cy="209" r="27" fill="none" stroke="#0a1217" strokeWidth="2" />
        <path d="M287 172V246M250 209H324" stroke="#0a1217" strokeWidth="1.4" />
        <path d="M306 228L348 280H480" fill="none" stroke="#0a1217" strokeWidth="1.4" />
      </g>
      <g className="plan-text">
        <text x="352" y="274" fontWeight="600">Impact, 3 Mar 18:40</text>
        <text x="24" y="284">MILL RD</text>
        <text x="506" y="86" transform="rotate(90 506 86)" textAnchor="middle">STATION ST</text>
        <text x="146" y="171" className="plan-note">White van</text>
        <text x="294" y="171" className="plan-note">Blue car, stationary</text>
      </g>
      <g transform="translate(604 40)" stroke="#0a1217" fill="none" strokeWidth="1.4">
        <circle r="17" fill="#fff" /><path d="M0 11V-11M-5 -4L0 -11L5 -4" />
      </g>
    </svg>
  )
}

const stamp = (iso: string) => (iso.length === 10 ? fmtTime(iso).split(',')[0] : fmtTime(iso))
const ms = (iso: string) => new Date(iso.length === 19 ? `${iso}Z` : iso).getTime()

/** How far an event is from the reported loss, in words. Date-only events are compared by calendar day. */
export function offsetFromLoss(time: string, loss: string): string {
  if (time.length === 10) {
    const d = Math.round((ms(time) - ms(loss.slice(0, 10))) / 86400000)
    return d === 0 ? 'same day' : `${Math.abs(d)} d ${d < 0 ? 'before' : 'after'}`
  }
  const m = Math.round((ms(time) - ms(loss)) / 60000)
  if (Number.isNaN(m)) return ''
  const a = Math.abs(m)
  const size = a >= 1440 ? `${Math.floor(a / 1440)} d ${Math.floor((a % 1440) / 60)} h` : a >= 60 ? `${Math.floor(a / 60)} h ${a % 60} min` : `${a} min`
  return `${size} ${m < 0 ? 'before' : 'after'}`
}

export function TimelinePlan({ items, nameOf }: { items: TimelineItem[]; nameOf: (id: string) => string }) {
  const start = items.find((t) => t.label === 'Policy starts')
  const end = items.find((t) => t.label === 'Policy ends')
  const stops = items.filter((t) => t !== start && t !== end)
  const lossAt = stops.findIndex((t) => t.source === 'fnol')
  const firstConflict = stops.findIndex((t) => t.conflict)
  const loss = lossAt >= 0 ? stops[lossAt].time : ''
  const n = stops.length
  const showGap = firstConflict >= 0 && firstConflict < lossAt
  return (
    <div className="plan-scroll" tabIndex={0} role="group" aria-label="Case timeline">
      <div className="plan-track" style={{ '--n': n } as CSSProperties}>
        <div className="plan-inner">
        {showGap && (
          <div className="dim dim-gap" style={{ left: `${((firstConflict + 0.5) / n) * 100}%`, width: `${((lossAt - firstConflict) / n) * 100}%` }}>
            <span>{offsetFromLoss(stops[firstConflict].time, loss)} the reported loss</span></div>)}
        {lossAt >= 0 && <div className="loss-line" style={{ left: `${((lossAt + 0.5) / n) * 100}%` }} aria-hidden="true" />}
        <ol className="stops">
          {stops.map((t, i) => {
            const isLoss = i === lossAt
            return (
              <li key={`${t.source}-${t.label}-${t.time}`}
                className={`stop ${i % 2 ? 'below' : 'above'} ${isLoss ? 'loss' : ''} ${t.conflict ? 'conflict' : ''} ${t.status !== 'current' ? 'stale' : ''}`}>
                <span className="stop-dot" aria-hidden="true" />
                <div className="stop-card">
                  <time>{stamp(t.time)}</time>
                  <b>{t.label}</b>
                  {!isLoss && <span className="stop-src">{nameOf(t.source)}</span>}
                  <span className="stop-foot"><EpiBadge type={t.epistemic_type} />
                    {t.status !== 'current' && <Status value={t.status} />}
                    {t.conflict ? <span className="conflict-note">Conflicts with claim</span>
                      : !isLoss && loss && <span className="stop-off">{offsetFromLoss(t.time, loss)}</span>}</span>
                </div>
              </li>)
          })}
        </ol>
        </div>
        {start && end && <div className="dim dim-cover"><span>Policy cover, {stamp(start.time.slice(0, 10))} to {stamp(end.time.slice(0, 10))}</span></div>}
      </div>
    </div>
  )
}
