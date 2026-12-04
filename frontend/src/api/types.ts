export type DocumentStatus =
  | 'uploaded'
  | 'processing'
  | 'needs_review'
  | 'approved'
  | 'rejected'
  | 'failed'

export type Severity = 'info' | 'warning' | 'error'

export interface SessionState {
  required: boolean
  authenticated: boolean
  reviewer: string
}

export interface Flag {
  code: string
  severity: Severity
  field: string | null
  message: string
  meta: Record<string, unknown>
  blocking: boolean
}

export type Totals = Record<string, string | null>

export interface Validation {
  flags?: Flag[]
  totals?: Totals
  checked_at?: string | null
}

export interface Evidence {
  page: number | null
  excerpt: string | null
  bbox: number[] | null
}

export interface TaxLine {
  tax_type: string | null
  rate: string | null
  amount: string | null
}

export interface DiscountLine {
  description: string | null
  amount: string | null
}

export interface LineItem {
  description: string
  quantity: string | null
  unit_price: string | null
  amount: string | null
}

export interface InvoiceData {
  supplier_name: string | null
  supplier_tax_id: string | null
  invoice_number: string | null
  invoice_type: string | null
  issue_date: string | null
  due_date: string | null
  currency: string | null
  net_amount: string | null
  taxes: TaxLine[]
  discounts: DiscountLine[]
  total_amount: string | null
  line_items: LineItem[]
  field_evidence: Record<string, Evidence>
  confidence: Record<string, number>
  model_flags: string[]
}

export interface Extraction {
  id: string
  attempt_no: number
  provider: string
  model: string
  prompt_version: string
  schema_version: string
  schema_valid: boolean
  data: Record<string, unknown>
  validation: Validation
  latency_ms: number
  prompt_tokens: number
  completion_tokens: number
  cost_usd: number
  attempts: number
  created_at: string
}

export interface Review {
  reviewer: string
  status: 'pending' | 'approved' | 'rejected'
  corrected_data: InvoiceData | null
  corrected_fields: string[]
  notes: string | null
  reviewed_at: string | null
}

export interface DocumentActions {
  can_retry: boolean
  can_review: boolean
  can_approve: boolean
  can_reject: boolean
  is_terminal: boolean
}

export interface DocumentSummary {
  id: string
  original_filename: string
  status: DocumentStatus
  uploaded_at: string | null
  page_count: number
  needs_ocr: boolean
  supplier_name: string | null
  invoice_number: string | null
  total_amount: string | null
  currency: string | null
  errors: number
  warnings: number
  error_code: string | null
  error_message: string | null
}

export interface AuditEvent {
  event_type: string
  actor: string
  details: Record<string, unknown>
  created_at: string
}

export interface DocumentDetail extends DocumentSummary {
  extraction: Extraction | null
  review: Review | null
  effective_data: InvoiceData | null
  validation: Validation
  actions: DocumentActions
  pdf_url: string | null
  page_links: Record<string, string>
  approvable: boolean
  audit: AuditEvent[]
}

export interface DocumentList {
  items: DocumentSummary[]
  total: number
  limit: number
  offset: number
}

export interface UploadResponse {
  id: string
  status: DocumentStatus
  duplicate: boolean
  detail_url: string
}

export interface OperationalMetrics {
  documents_by_status: Record<string, number>
  documents_total: number
  extractions_total: number
  schema_valid_rate: number | null
  documents_with_corrections: number
  latency_ms_p50: number
  latency_ms_p95: number
  cost_usd_total: number
  flags_by_code: Record<string, number>
}

export interface EvalField {
  field: string
  expected_present: number
  correct: number
  accuracy: number
  missing_total: number
  missing_correct: number
  hallucinated: number
}

export interface EvalFailure {
  document: string
  field: string
  expected: string | null
  predicted: string | null
  tag: string
}

export interface EvalSummary {
  documents: number
  documents_evaluated: number
  documents_no_text_layer: number
  documents_with_pipeline_error: number
  llm_calls: number
  schema_valid_rate: number
  field_accuracy: number
  documents_fully_correct: number
  documents_with_blocking_errors: number
  clean_extractions: number
  hallucination_rate: number
  missing_detection_rate: number
  avg_latency_ms: number
  p95_latency_ms: number
  total_cost_usd: number
  auto_approved: number
}

export interface EvalReport {
  generated_at: string
  provider: string
  model: string
  split: string
  dataset: { total: number; dev: number; holdout: number; seed?: number }
  summary: EvalSummary
  fields: EvalField[]
  failures: EvalFailure[]
  by_tag: Record<
    string,
    { documents: number; fields_ok: number; fields_total: number; accuracy: number | null }
  >
  limitations?: string[]
}

export interface MetricsResponse {
  operational: OperationalMetrics
  evaluation: EvalReport | null
  provider: { name: string; model: string }
}

export interface DocumentQuery {
  status?: string
  limit?: number
  offset?: number
}

export interface ApprovalPayload {
  data?: Record<string, unknown>
  force?: boolean
  force_reason?: string
  notes?: string
}

export interface ApiClient {
  getSession(): Promise<SessionState>
  login(token: string): Promise<SessionState>
  logout(): Promise<SessionState>
  listDocuments(params?: DocumentQuery): Promise<DocumentList>
  getDocument(id: string): Promise<DocumentDetail>
  uploadDocument(file: File, onProgress?: (percent: number) => void): Promise<UploadResponse>
  retryDocument(id: string): Promise<{ id: string; accepted: boolean }>
  saveCorrections(
    id: string,
    data: Record<string, unknown>,
    notes?: string,
  ): Promise<DocumentDetail>
  approve(id: string, payload: ApprovalPayload): Promise<DocumentDetail>
  reject(id: string, reason: string): Promise<DocumentDetail>
  getMetrics(): Promise<MetricsResponse>
  health(): Promise<{ status: string; provider: string }>
}
