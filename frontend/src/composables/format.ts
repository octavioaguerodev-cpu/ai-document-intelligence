export interface StatusMeta {
  label: string
}

const STATUS: Record<string, string> = {
  uploaded: 'Subido',
  processing: 'Procesando',
  needs_review: 'Para revisar',
  approved: 'Aprobado',
  rejected: 'Rechazado',
  failed: 'Falló',
}

export function statusMeta(status: string): StatusMeta {
  return { label: STATUS[status] ?? status }
}

export function formatAmount(value: string | null | undefined, currency?: string | null): string {
  if (value === null || value === undefined || value === '') return '—'
  const number = Number(value)
  if (!Number.isFinite(number)) return String(value)
  const formatted = new Intl.NumberFormat('es-AR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(number)
  return currency ? `${formatted} ${currency}` : formatted
}

export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('es-AR', { dateStyle: 'short', timeStyle: 'short' })
}

export function formatDateInput(value: string | null | undefined): string {
  if (!value) return ''
  const parts = value.slice(0, 10).split('-')
  if (parts.length === 3) return `${parts[2]}/${parts[1]}/${parts[0]}`
  return value
}

export function severityIcon(severity: string): string {
  if (severity === 'error') return 'error'
  if (severity === 'warning') return 'warning'
  return 'info'
}
