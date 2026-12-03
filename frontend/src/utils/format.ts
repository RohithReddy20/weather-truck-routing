export function formatDuration(seconds: number): string {
  const minutes = Math.round(seconds / 60)
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  if (h === 0) return `${m}m`
  return `${h}h ${m.toString().padStart(2, '0')}m`
}

export function formatMiles(miles: number, digits = 1): string {
  return miles.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

export function formatCompactMiles(miles: number): string {
  if (miles === 0) return '0'
  if (miles < 10) return miles.toFixed(1)
  return Math.round(miles).toLocaleString('en-US')
}

const dateTime = new Intl.DateTimeFormat('en-US', {
  weekday: 'short',
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
  timeZoneName: 'short',
})
const timeOnly = new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit' })
const dayTime = new Intl.DateTimeFormat('en-US', { weekday: 'short', hour: 'numeric', minute: '2-digit' })

export function formatDateTime(value: string | number | Date): string {
  return dateTime.format(new Date(value))
}

export function formatTime(value: string | number | Date): string {
  return timeOnly.format(new Date(value))
}

export function formatDayTime(value: string | number | Date): string {
  return dayTime.format(new Date(value))
}

export function formatLbs(lbs: number): string {
  return `${lbs.toLocaleString('en-US')} lb`
}

/** Value for an <input type="datetime-local"> in the browser's timezone. */
export function toLocalInputValue(date: Date): string {
  const pad = (n: number) => n.toString().padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function nextQuarterHour(now = new Date()): Date {
  const d = new Date(now)
  d.setSeconds(0, 0)
  const add = 15 - (d.getMinutes() % 15)
  d.setMinutes(d.getMinutes() + add)
  return d
}

export function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!)
}
