export interface StatusMeta {
  label: string
  color: string
  textColor: string
  icon: string
}

const STATUS: Record<string, StatusMeta> = {
  uploaded: { label: 'Subido', color: 'blue-grey-6', textColor: 'white', icon: 'cloud_upload' },
  processing: { label: 'Procesando', color: 'info', textColor: 'white', icon: 'sync' },
  needs_review: { label: 'Para revisar', color: 'warning', textColor: 'black', icon: 'rate_review' },
  approved: { label: 'Aprobado', color: 'positive', textColor: 'white', icon: 'check_circle' },
  rejected: { label: 'Rechazado', color: 'negative', textColor: 'white', icon: 'cancel' },
  failed: { label: 'Falló', color: 'grey-7', textColor: 'white', icon: 'error' },
}

export function statusMeta(status: string): StatusMeta {
  return STATUS[status] ?? { label: status, color: 'grey', textColor: 'white', icon: 'help' }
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

export function formatRatio(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${value.toFixed(digits)}`
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('es-AR', { dateStyle: 'short', timeStyle: 'short' })
}

export function severityIcon(severity: string): string {
  if (severity === 'error') return 'error'
  if (severity === 'warning') return 'warning'
  return 'info'
}

export function severityColor(severity: string): string {
  if (severity === 'error') return 'negative'
  if (severity === 'warning') return 'warning'
  return 'info'
}
