import type {
  ApiClient,
  ApprovalPayload,
  DocumentActions,
  DocumentDetail,
  DocumentList,
  DocumentQuery,
  DocumentStatus,
  DocumentSummary,
  Flag,
  InvoiceData,
  MetricsResponse,
  SessionState,
  UploadResponse,
} from './types'

/**
 * Demo API: same interface as the real client, no network.
 *
 * The fixtures are captured from the real app (see scripts/make_demo_fixtures.py).
 * The JSON is imported lazily so the production bundle does not pay for it.
 * Actions mutate an in-memory store; a reload restores the fixtures.
 */

interface DemoDocumentEntry {
  detail: DocumentDetail
  pdf_base64: string
  page_images: Record<string, string>
}

interface DemoFixtures {
  generated_at: string
  notice: string
  documents: DemoDocumentEntry[]
  metrics: MetricsResponse
}

const REVIEWER = 'demo-reviewer'

let state: Map<string, DocumentDetail> | null = null
let metricsFixture: MetricsResponse | null = null
let loading: Promise<void> | null = null

type ScalarField =
  | 'supplier_name'
  | 'invoice_number'
  | 'issue_date'
  | 'total_amount'
  | 'currency'

const REQUIRED: Array<[ScalarField, string]> = [
  ['supplier_name', 'Supplier name'],
  ['invoice_number', 'Invoice number'],
  ['issue_date', 'Issue date'],
  ['total_amount', 'Total amount'],
  ['currency', 'Currency'],
]

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function nowIso(): string {
  return new Date().toISOString()
}

function nextId(): string {
  const random =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : Math.random().toString(16).slice(2)
  return random.replace(/-/g, '')
}

function toBlobUrl(base64: string): string {
  const binary = atob(base64)
  const bytes = new Uint8Array(binary.length)
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index)
  }
  return URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }))
}

function toNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

function normalizeAmount(value: unknown): string | null {
  if (value === null || value === undefined || value === '') return null
  let text = String(value).trim().replace(/[^\d,.\-]/g, '')
  if (!text) return null
  const lastComma = text.lastIndexOf(',')
  const lastDot = text.lastIndexOf('.')
  if (lastComma > lastDot) {
    text = text.replace(/\./g, '').replace(',', '.')
  } else {
    text = text.replace(/,/g, '')
  }
  const number = Number(text)
  return Number.isFinite(number) ? number.toFixed(2) : null
}

function demoError(status: number, message: string): never {
  const error = new Error(message) as Error & {
    response: { status: number; data: { detail: { message: string } } }
  }
  error.response = { status, data: { detail: { message } } }
  throw error
}

async function init(): Promise<void> {
  // Served as a static file so the normal build does not depend on the demo
  // fixtures at compile time. The URL respects the Vite base (/ or /app/).
  const response = await fetch(`${import.meta.env.BASE_URL}demo/fixtures.json`)
  if (!response.ok) {
    throw new Error('Demo fixtures are not available.')
  }
  const data = (await response.json()) as unknown as DemoFixtures
  metricsFixture = data.metrics
  const map = new Map<string, DocumentDetail>()
  for (const entry of data.documents) {
    const detail = clone(entry.detail)
    detail.pdf_url = toBlobUrl(entry.pdf_base64)
    detail.page_links = { ...entry.page_images }
    recompute(detail)
    map.set(detail.id, detail)
  }
  state = map
}

async function ensure(): Promise<Map<string, DocumentDetail>> {
  if (!state) {
    if (!loading) loading = init()
    await loading
  }
  return state as Map<string, DocumentDetail>
}

function actionsFor(status: DocumentStatus): DocumentActions {
  return {
    can_retry: status === 'needs_review' || status === 'failed' || status === 'rejected',
    can_review: status === 'needs_review',
    can_approve: status === 'needs_review',
    can_reject: status === 'needs_review' || status === 'failed',
    is_terminal: status === 'approved',
  }
}

function recompute(detail: DocumentDetail): void {
  const data = detail.effective_data
  const existing = detail.validation?.flags ?? []
  const flags: Flag[] = existing.filter(
    (flag) => flag.code !== 'missing_required' && flag.code !== 'total_mismatch',
  )

  for (const [field, label] of REQUIRED) {
    if (!data?.[field]) {
      flags.push({
        code: 'missing_required',
        severity: 'error',
        field,
        message: `${label} is required and was not extracted.`,
        meta: {},
        blocking: true,
      })
    }
  }

  if (data) {
    const net = toNumber(data.net_amount)
    const total = toNumber(data.total_amount)
    const taxes = (data.taxes ?? []).reduce((sum, tax) => sum + (toNumber(tax.amount) ?? 0), 0)
    const discounts = (data.discounts ?? []).reduce(
      (sum, discount) => sum + (toNumber(discount.amount) ?? 0),
      0,
    )
    if (net !== null && total !== null && Math.abs(net + taxes - discounts - total) > 0.01) {
      flags.push({
        code: 'total_mismatch',
        severity: 'error',
        field: 'total_amount',
        message: `Reported total ${total.toFixed(2)} does not match net + taxes - discounts.`,
        meta: {},
        blocking: true,
      })
    }
  }

  detail.validation = { ...detail.validation, flags }
  detail.errors = flags.filter((flag) => flag.severity === 'error').length
  detail.warnings = flags.filter((flag) => flag.severity === 'warning').length
  detail.approvable = !flags.some((flag) => flag.blocking)
  detail.actions = actionsFor(detail.status)
  detail.supplier_name = data?.supplier_name ?? null
  detail.invoice_number = data?.invoice_number ?? null
  detail.total_amount = data?.total_amount ?? null
  detail.currency = data?.currency ?? null
}

function summaryOf(detail: DocumentDetail): DocumentSummary {
  return {
    id: detail.id,
    original_filename: detail.original_filename,
    status: detail.status,
    uploaded_at: detail.uploaded_at,
    page_count: detail.page_count,
    needs_ocr: detail.needs_ocr,
    supplier_name: detail.supplier_name,
    invoice_number: detail.invoice_number,
    total_amount: detail.total_amount,
    currency: detail.currency,
    errors: detail.errors,
    warnings: detail.warnings,
    error_code: detail.error_code,
    error_message: detail.error_message,
  }
}

function audit(detail: DocumentDetail, eventType: string, details: Record<string, unknown> = {}) {
  detail.audit = [
    {
      event_type: eventType,
      actor: REVIEWER,
      details: { demo: true, ...details },
      created_at: nowIso(),
    },
    ...detail.audit,
  ]
}

function applyCorrections(
  detail: DocumentDetail,
  data: Record<string, unknown>,
  notes?: string,
): DocumentDetail {
  const current = { ...(detail.effective_data ?? {}) } as Record<string, unknown>
  const changed: string[] = []

  for (const [key, raw] of Object.entries(data)) {
    let value: unknown = raw
    if (raw === null || raw === '') {
      value = null
    } else if (key === 'net_amount' || key === 'total_amount') {
      value = normalizeAmount(raw)
    } else if (typeof raw === 'string') {
      value = raw.trim()
    }
    if (key === 'currency' && typeof value === 'string') {
      value = value.toUpperCase()
    }
    if (JSON.stringify(value) !== JSON.stringify(current[key] ?? null)) {
      changed.push(key)
    }
    current[key] = value
  }

  detail.effective_data = current as unknown as InvoiceData
  detail.review = {
    reviewer: REVIEWER,
    status: 'pending',
    corrected_data: detail.effective_data,
    corrected_fields: changed,
    notes: notes ?? detail.review?.notes ?? null,
    reviewed_at: null,
  }
  audit(detail, 'review_saved', { changed_fields: changed })
  recompute(detail)
  return detail
}

export const demoApi: ApiClient = {
  async getSession(): Promise<SessionState> {
    return { required: false, authenticated: true, reviewer: REVIEWER }
  },

  async login(): Promise<SessionState> {
    return { required: false, authenticated: true, reviewer: REVIEWER }
  },

  async logout(): Promise<SessionState> {
    return { required: false, authenticated: true, reviewer: REVIEWER }
  },

  async listDocuments(params: DocumentQuery = {}): Promise<DocumentList> {
    const map = await ensure()
    let items = [...map.values()]
      .map(summaryOf)
      .sort((left, right) => (right.uploaded_at ?? '').localeCompare(left.uploaded_at ?? ''))
    if (params.status) items = items.filter((item) => item.status === params.status)
    const total = items.length
    const limit = params.limit ?? 20
    const offset = params.offset ?? 0
    return { items: items.slice(offset, offset + limit), total, limit, offset }
  },

  async getDocument(id: string): Promise<DocumentDetail> {
    const map = await ensure()
    const detail = map.get(id)
    if (!detail) demoError(404, 'Documento no encontrado (demo).')
    return clone(detail)
  },

  async uploadDocument(file: File): Promise<UploadResponse> {
    const map = await ensure()
    const template = [...map.values()].find((item) => item.status === 'needs_review') ?? [
      ...map.values(),
    ][0]
    const detail = clone(template)
    detail.id = nextId()
    detail.original_filename = file.name || 'demo-upload.pdf'
    detail.uploaded_at = nowIso()
    detail.status = 'needs_review'
    detail.review = null
    detail.error_code = null
    detail.error_message = null
    if (detail.extraction) {
      detail.extraction = {
        ...detail.extraction,
        id: nextId(),
        attempt_no: 1,
        created_at: nowIso(),
      }
    }
    if (detail.effective_data) {
      detail.effective_data = {
        ...detail.effective_data,
        invoice_number: `0009-${String(Date.now()).slice(-8)}`,
      }
    }
    detail.audit = []
    audit(detail, 'uploaded', { filename: detail.original_filename })
    audit(detail, 'extraction_completed', { simulated: true })
    recompute(detail)
    map.set(detail.id, detail)
    return {
      id: detail.id,
      status: detail.status,
      duplicate: false,
      detail_url: `/documents/${detail.id}`,
    }
  },

  async retryDocument(id: string): Promise<{ id: string; accepted: boolean }> {
    const map = await ensure()
    const detail = map.get(id)
    if (!detail) demoError(404, 'Documento no encontrado (demo).')
    if (detail.extraction) {
      detail.extraction = { ...detail.extraction, attempt_no: detail.extraction.attempt_no + 1 }
    }
    detail.status = 'needs_review'
    detail.error_code = null
    detail.error_message = null
    audit(detail, 'retry_requested')
    recompute(detail)
    return { id, accepted: true }
  },

  async saveCorrections(
    id: string,
    data: Record<string, unknown>,
    notes?: string,
  ): Promise<DocumentDetail> {
    const map = await ensure()
    const detail = map.get(id)
    if (!detail) demoError(404, 'Documento no encontrado (demo).')
    applyCorrections(detail, data, notes)
    return clone(detail)
  },

  async approve(id: string, payload: ApprovalPayload): Promise<DocumentDetail> {
    const map = await ensure()
    const detail = map.get(id)
    if (!detail) demoError(404, 'Documento no encontrado (demo).')
    if (payload.data) applyCorrections(detail, payload.data, payload.notes)

    const wasBlocked = !detail.approvable
    if (wasBlocked && !payload.force) {
      demoError(422, 'No se puede aprobar: hay errores bloqueantes. Corregí los datos.')
    }
    if (wasBlocked && payload.force && (payload.force_reason ?? '').trim().length < 10) {
      demoError(409, 'Un motivo escrito (10+ caracteres) es obligatorio para forzar la aprobación.')
    }

    detail.status = 'approved'
    detail.review = {
      reviewer: REVIEWER,
      status: 'approved',
      corrected_data: detail.effective_data,
      corrected_fields: detail.review?.corrected_fields ?? [],
      notes: payload.notes ?? detail.review?.notes ?? null,
      reviewed_at: nowIso(),
    }
    audit(detail, wasBlocked && payload.force ? 'forced_approval' : 'approved', {
      force_reason: payload.force_reason ?? null,
    })
    recompute(detail)
    return clone(detail)
  },

  async reject(id: string, reason: string): Promise<DocumentDetail> {
    const map = await ensure()
    const detail = map.get(id)
    if (!detail) demoError(404, 'Documento no encontrado (demo).')
    if (reason.trim().length < 4) demoError(409, 'Escribí un motivo de al menos 4 caracteres.')
    detail.status = 'rejected'
    detail.review = {
      reviewer: REVIEWER,
      status: 'rejected',
      corrected_data: detail.effective_data,
      corrected_fields: detail.review?.corrected_fields ?? [],
      notes: reason.trim(),
      reviewed_at: nowIso(),
    }
    audit(detail, 'rejected', { reason: reason.trim() })
    recompute(detail)
    return clone(detail)
  },

  async getMetrics(): Promise<MetricsResponse> {
    const map = await ensure()
    const base = metricsFixture as MetricsResponse
    const counts: Record<string, number> = {
      uploaded: 0,
      processing: 0,
      needs_review: 0,
      approved: 0,
      rejected: 0,
      failed: 0,
    }
    let corrections = 0
    for (const detail of map.values()) {
      counts[detail.status] = (counts[detail.status] ?? 0) + 1
      if (detail.review?.corrected_fields?.length) corrections += 1
    }
    return {
      ...base,
      operational: {
        ...base.operational,
        documents_by_status: counts,
        documents_total: map.size,
        extractions_total: map.size,
        documents_with_corrections: corrections,
      },
    }
  },

  async health(): Promise<{ status: string; provider: string }> {
    return { status: 'ok', provider: 'mock (demo)' }
  },
}
