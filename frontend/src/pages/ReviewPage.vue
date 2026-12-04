<template>
  <q-page>
    <q-banner v-if="detail?.status === 'failed'" class="alert error q-mb-md" rounded>
      <template #avatar><q-icon name="error" size="18px" /></template>
      <div>
        <strong>No se pudo procesar.</strong>
        Código <span class="mono">{{ detail?.error_code }}</span> — {{ detail?.error_message }}
      </div>
    </q-banner>

    <q-banner
      v-if="detail && (detail.status === 'uploaded' || detail.status === 'processing')"
      class="alert warning q-mb-md"
      rounded
    >
      <template #avatar><q-spinner size="16px" color="warning" /></template>
      Procesando el documento. Los campos aparecerán cuando termine.
    </q-banner>

    <div class="row items-center q-gutter-md q-mb-md">
      <div class="col">
        <h1 class="page-title">{{ detail?.original_filename ?? 'Documento' }}</h1>
        <div class="row items-center q-gutter-sm q-mt-xs text-caption muted">
          <StatusChip v-if="detail" :status="detail.status" />
          <span v-if="detail">{{ detail.page_count }} página(s)</span>
          <span v-if="detail?.uploaded_at">{{ formatDateTime(detail.uploaded_at) }}</span>
          <span v-if="detail?.extraction">
            {{ detail.extraction.provider }} / {{ detail.extraction.model }} ·
            {{ detail.extraction.latency_ms }} ms
          </span>
          <span v-if="detail?.needs_ocr" class="mini-tag">sin capa de texto</span>
        </div>
      </div>
      <div class="row q-gutter-sm items-center">
        <q-btn class="btn-ghost" flat no-caps icon="arrow_back" label="Volver" to="/" />
        <q-btn
          v-if="detail?.actions.can_retry"
          outline
          icon="refresh"
          label="Reintentar"
          @click="retry"
        />
        <q-btn
          v-if="detail?.actions.can_reject"
          outline
          color="negative"
          icon="block"
          label="Rechazar"
          @click="rejectDialog = true"
        />
      </div>
    </div>

    <q-banner v-if="detail?.status === 'approved'" class="alert success q-mb-md" rounded>
      <template #avatar><q-icon name="check_circle" size="18px" /></template>
      Aprobado
      <span v-if="detail?.review?.reviewed_at"> el {{ formatDateTime(detail?.review?.reviewed_at) }}</span>
      <span v-if="detail?.review?.reviewer"> por {{ detail?.review?.reviewer }}</span>.
      <span v-if="detail?.review?.corrected_fields?.length">
        Campos corregidos: {{ detail?.review?.corrected_fields?.join(', ') }}.
      </span>
    </q-banner>

    <div v-if="loading && !detail" class="row justify-center q-pa-xl">
      <q-spinner size="42px" color="primary" />
    </div>

    <div v-else-if="detail" class="review-grid">
      <q-card class="pdf-card">
        <q-card-section class="row items-center justify-between">
          <div class="text-subtitle1">Documento original</div>
          <q-btn
            v-if="detail.pdf_url"
            flat
            dense
            icon="open_in_new"
            label="Abrir PDF"
            :href="detail.pdf_url"
            target="_blank"
          />
        </q-card-section>
        <q-card-section class="q-pt-none">
          <iframe v-if="pdfSrc" class="pdf-frame" :src="pdfSrc" title="Vista previa del PDF" />
          <div v-else class="text-grey-6">El PDF no está disponible.</div>
        </q-card-section>
      </q-card>

      <q-card>
        <q-card-section class="row items-center justify-between">
          <div class="row items-center q-gutter-sm">
            <div class="text-subtitle1">Datos extraídos</div>
            <q-badge v-if="detail.extraction && !detail.extraction.schema_valid" color="negative">
              schema inválido
            </q-badge>
            <q-badge v-if="detail.extraction" outline color="grey-7">
              intento {{ detail.extraction.attempt_no }}
            </q-badge>
            <q-badge v-if="detail.review?.corrected_fields?.length" color="primary">
              {{ detail.review?.corrected_fields?.length }} corregido(s)
            </q-badge>
          </div>
          <q-btn
            v-if="detail.extraction"
            flat
            dense
            icon="info"
            @click="showExtraction = !showExtraction"
          >
            <q-tooltip>Detalle técnico de la extracción</q-tooltip>
          </q-btn>
        </q-card-section>

        <q-card-section v-if="showExtraction && detail.extraction" class="q-pt-none q-pb-sm">
          <q-markup-table dense flat class="text-caption">
            <tbody>
              <tr>
                <td>Prompt</td>
                <td class="mono">{{ detail.extraction.prompt_version }}</td>
                <td>Schema</td>
                <td class="mono">{{ detail.extraction.schema_version }}</td>
              </tr>
              <tr>
                <td>Tokens</td>
                <td>{{ detail.extraction.prompt_tokens }} + {{ detail.extraction.completion_tokens }}</td>
                <td>Costo</td>
                <td>${{ detail.extraction.cost_usd }}</td>
              </tr>
            </tbody>
          </q-markup-table>
        </q-card-section>

        <q-card-section class="q-pt-none">
          <q-banner
            v-if="detail.status === 'needs_review' && !detail.approvable"
            class="alert warning q-mb-md"
            rounded
            dense
          >
            Hay errores bloqueantes. Corregí los datos o forzá la aprobación con un motivo escrito.
          </q-banner>

          <FlagList v-if="flags.length" :flags="flags" class="q-mb-md" />

          <TotalsGrid :totals="totals" class="q-mb-md" />

          <q-form @submit.prevent="save">
            <div class="row q-col-gutter-sm">
              <div v-for="field in fields" :key="field.key" class="col-12 col-sm-6">
                <div class="row items-center justify-between">
                  <span class="field-label">{{ field.label }}</span>
                  <div class="row items-center q-gutter-xs">
                    <q-badge v-if="confidenceFor(field.key) !== null" outline color="grey-7">
                      {{ formatPercent(confidenceFor(field.key) ?? 0) }}
                    </q-badge>
                    <q-btn
                      v-if="pageLink(field.key)"
                      flat
                      dense
                      size="sm"
                      icon="my_location"
                      @click="openEvidence(field.key)"
                    >
                      <q-tooltip>Ver evidencia en el PDF</q-tooltip>
                    </q-btn>
                  </div>
                </div>
                <q-input
                  v-model="form[field.key]"
                  outlined
                  dense
                  :disable="!canEdit"
                  :placeholder="field.placeholder"
                  :error="flaggedFields.has(field.key)"
                  :error-message="fieldError(field.key)"
                />
              </div>
            </div>

            <q-expansion-item icon="notes" label="Notas de revisión" class="q-mt-sm">
              <q-input v-model="notes" type="textarea" autogrow outlined dense :disable="!canEdit" />
            </q-expansion-item>

            <div v-if="canEdit" class="row items-center q-gutter-sm q-mt-md">
              <q-btn
                type="submit"
                outline
                color="primary"
                icon="save"
                label="Guardar correcciones"
                :loading="saving"
              />
              <q-space />
              <q-toggle v-if="!detail.approvable" v-model="force" label="Forzar aprobación" color="negative" />
              <q-input
                v-if="!detail.approvable && force"
                v-model="forceReason"
                dense
                outlined
                placeholder="Motivo (10+ caracteres)"
                style="min-width: 250px"
              />
              <q-btn
                color="primary"
                unelevated
                icon="check"
                label="Aprobar"
                :loading="approving"
                @click="approve"
              />
            </div>
          </q-form>

          <q-expansion-item
            v-if="taxes.length"
            icon="percent"
            :label="`${taxes.length} impuesto(s)`"
            class="q-mt-md"
          >
            <q-markup-table dense flat>
              <thead>
                <tr>
                  <th class="text-left">Tipo</th>
                  <th class="text-right">Tasa</th>
                  <th class="text-right">Importe</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(tax, index) in taxes" :key="index">
                  <td>{{ tax.tax_type ?? '—' }}</td>
                  <td class="text-right">{{ tax.rate ?? '—' }}</td>
                  <td class="text-right">{{ formatAmount(tax.amount) }}</td>
                </tr>
              </tbody>
            </q-markup-table>
          </q-expansion-item>

          <q-expansion-item
            v-if="lineItems.length"
            icon="list"
            :label="`${lineItems.length} línea(s) de detalle`"
            class="q-mt-sm"
          >
            <q-markup-table dense flat>
              <thead>
                <tr>
                  <th class="text-left">Descripción</th>
                  <th class="text-right">Cant.</th>
                  <th class="text-right">P. unit.</th>
                  <th class="text-right">Importe</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(item, index) in lineItems" :key="index">
                  <td>{{ item.description }}</td>
                  <td class="text-right">{{ item.quantity ?? '—' }}</td>
                  <td class="text-right">{{ formatAmount(item.unit_price) }}</td>
                  <td class="text-right">{{ formatAmount(item.amount) }}</td>
                </tr>
              </tbody>
            </q-markup-table>
            <div class="text-caption text-grey-6 q-pa-sm">
              La edición de líneas e impuestos está disponible por API.
            </div>
          </q-expansion-item>

          <AuditTrail v-if="detail.audit.length" :events="detail.audit" class="q-mt-md" />
        </q-card-section>
      </q-card>
    </div>

    <EvidenceDialog
      v-model="evidenceOpen"
      :field="evidenceField"
      :url="evidenceUrl"
      :excerpt="evidenceExcerpt"
    />

    <q-dialog v-model="rejectDialog">
      <q-card style="min-width: 360px">
        <q-card-section class="text-subtitle1">Rechazar documento</q-card-section>
        <q-card-section class="q-pt-none">
          <q-input
            v-model="rejectReason"
            type="textarea"
            outlined
            dense
            label="Motivo (queda auditado)"
            autogrow
          />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancelar" v-close-popup />
          <q-btn color="negative" label="Rechazar" :loading="rejecting" @click="reject" />
        </q-card-actions>
      </q-card>
    </q-dialog>
  </q-page>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api } from '@/api/client'
import { errorMessage } from '@/api/errors'
import type { DocumentDetail, Flag, Totals } from '@/api/types'
import AuditTrail from '@/components/AuditTrail.vue'
import EvidenceDialog from '@/components/EvidenceDialog.vue'
import FlagList from '@/components/FlagList.vue'
import StatusChip from '@/components/StatusChip.vue'
import TotalsGrid from '@/components/TotalsGrid.vue'
import { formatAmount, formatDateInput, formatDateTime, formatPercent } from '@/composables/format'

const route = useRoute()
const router = useRouter()
const $q = useQuasar()

const id = computed(() => String(route.params.id))
const detail = ref<DocumentDetail | null>(null)
const loading = ref(true)
const saving = ref(false)
const approving = ref(false)
const rejecting = ref(false)
const showExtraction = ref(false)

const notes = ref('')
const force = ref(false)
const forceReason = ref('')

const rejectDialog = ref(false)
const rejectReason = ref('')

const evidenceOpen = ref(false)
const evidenceField = ref('')

type FieldKey =
  | 'supplier_name'
  | 'supplier_tax_id'
  | 'invoice_number'
  | 'invoice_type'
  | 'issue_date'
  | 'due_date'
  | 'currency'
  | 'net_amount'
  | 'total_amount'

type ReviewForm = Record<FieldKey, string>

const FIELD_KEYS: FieldKey[] = [
  'supplier_name',
  'supplier_tax_id',
  'invoice_number',
  'invoice_type',
  'issue_date',
  'due_date',
  'currency',
  'net_amount',
  'total_amount',
]

const fields: { key: FieldKey; label: string; placeholder?: string }[] = [
  { key: 'supplier_name', label: 'Proveedor' },
  { key: 'supplier_tax_id', label: 'CUIT / ID fiscal' },
  { key: 'invoice_number', label: 'Número de comprobante' },
  { key: 'invoice_type', label: 'Tipo de comprobante' },
  { key: 'issue_date', label: 'Fecha de emisión', placeholder: 'dd/mm/aaaa' },
  { key: 'due_date', label: 'Fecha de vencimiento', placeholder: 'dd/mm/aaaa' },
  { key: 'currency', label: 'Moneda', placeholder: 'ARS' },
  { key: 'net_amount', label: 'Neto', placeholder: '1500,00' },
  { key: 'total_amount', label: 'Total', placeholder: '1500,00' },
]

function emptyForm(): ReviewForm {
  return FIELD_KEYS.reduce((form, key) => ({ ...form, [key]: '' }), {} as ReviewForm)
}

const form = reactive<ReviewForm>(emptyForm())

const flags = computed<Flag[]>(() => detail.value?.validation?.flags ?? [])
const totals = computed<Totals>(() => detail.value?.validation?.totals ?? {})
const canEdit = computed(() => detail.value?.actions.can_review ?? false)
const taxes = computed(() => detail.value?.effective_data?.taxes ?? [])
const lineItems = computed(() => detail.value?.effective_data?.line_items ?? [])
const pdfSrc = computed(() =>
  detail.value?.pdf_url ? `${detail.value.pdf_url}#page=1&zoom=page-width` : '',
)

const flaggedFields = computed(() => {
  const set = new Set<string>()
  for (const flag of flags.value) {
    if (flag.field) set.add(flag.field)
  }
  return set
})

const evidenceUrl = computed(
  () => detail.value?.page_links?.[evidenceField.value] ?? '',
)
const evidenceExcerpt = computed(
  () => detail.value?.effective_data?.field_evidence?.[evidenceField.value]?.excerpt ?? '',
)

function syncForm() {
  const data = detail.value?.effective_data
  for (const key of FIELD_KEYS) {
    const raw = data?.[key] ?? ''
    if (!raw) {
      form[key] = ''
    } else if (key === 'net_amount' || key === 'total_amount') {
      form[key] = formatAmount(raw)
    } else if (key === 'issue_date' || key === 'due_date') {
      form[key] = formatDateInput(raw)
    } else {
      form[key] = raw
    }
  }
  notes.value = detail.value?.review?.notes ?? ''
}

function patch(): Record<string, string | null> {
  const result: Record<string, string | null> = {}
  for (const key of FIELD_KEYS) {
    const value = form[key].trim()
    result[key] = value || null
  }
  return result
}

function fieldError(key: string): string | undefined {
  const flag = flags.value.find(
    (candidate) =>
      candidate.field === key && (candidate.severity === 'error' || candidate.severity === 'warning'),
  )
  return flag?.message
}

function confidenceFor(key: string): number | null {
  const value = detail.value?.effective_data?.confidence?.[key]
  return typeof value === 'number' ? value : null
}

function pageLink(key: string): string | undefined {
  return detail.value?.page_links?.[key]
}

function openEvidence(key: string) {
  if (!pageLink(key)) return
  evidenceField.value = key
  evidenceOpen.value = true
}

function notifyError(error: unknown) {
  $q.notify({ type: 'negative', message: errorMessage(error), timeout: 6000 })
}

let pollTimer: ReturnType<typeof setTimeout> | undefined
let pollCount = 0
let mounted = false

function stopPolling() {
  if (pollTimer) clearTimeout(pollTimer)
  pollTimer = undefined
}

function schedulePoll() {
  stopPolling()
  if (!mounted || pollCount >= 40) return
  pollCount += 1
  pollTimer = setTimeout(() => {
    void load(true)
  }, 1200)
}

async function load(silent = false) {
  if (!silent) loading.value = true
  try {
    const data = await api.getDocument(id.value)
    detail.value = data
    syncForm()
    if (data.status === 'uploaded' || data.status === 'processing') {
      schedulePoll()
    } else {
      pollCount = 0
    }
  } catch (error) {
    if (!silent) notifyError(error)
    if ((error as { response?: { status?: number } })?.response?.status === 404) {
      void router.replace({ name: 'inbox' })
    }
  } finally {
    if (!silent) loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    detail.value = await api.saveCorrections(id.value, patch(), notes.value || undefined)
    syncForm()
    $q.notify({ type: 'positive', message: 'Correcciones guardadas.' })
  } catch (error) {
    notifyError(error)
  } finally {
    saving.value = false
  }
}

async function approve() {
  if (!detail.value) return
  approving.value = true
  try {
    detail.value = await api.approve(id.value, {
      data: patch(),
      force: force.value,
      force_reason: force.value ? forceReason.value : undefined,
      notes: notes.value || undefined,
    })
    syncForm()
    force.value = false
    forceReason.value = ''
    $q.notify({ type: 'positive', message: 'Documento aprobado.' })
  } catch (error) {
    notifyError(error)
    await load(true)
  } finally {
    approving.value = false
  }
}

async function reject() {
  if (rejectReason.value.trim().length < 4) {
    $q.notify({ type: 'warning', message: 'Escribí un motivo de al menos 4 caracteres.' })
    return
  }
  rejecting.value = true
  try {
    detail.value = await api.reject(id.value, rejectReason.value.trim())
    rejectDialog.value = false
    rejectReason.value = ''
    syncForm()
    $q.notify({ type: 'positive', message: 'Documento rechazado.' })
  } catch (error) {
    notifyError(error)
  } finally {
    rejecting.value = false
  }
}

async function waitForNewAttempt(previousAttempt: number) {
  for (let attempt = 0; attempt < 15; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 700))
    if (!mounted) return
    await load(true)
    const current = detail.value
    if (current?.extraction && current.extraction.attempt_no > previousAttempt) return
    if (current?.status === 'failed') return
  }
}

function retry() {
  const previous = detail.value?.extraction?.attempt_no ?? 0
  $q.dialog({
    title: 'Reintentar extracción',
    message: 'Se ejecutará una nueva extracción y se conservará el intento anterior.',
    cancel: true,
    persistent: true,
  }).onOk(async () => {
    try {
      await api.retryDocument(id.value)
      $q.notify({ type: 'info', message: 'Reintentando…' })
      await waitForNewAttempt(previous)
    } catch (error) {
      notifyError(error)
    }
  })
}

onMounted(() => {
  mounted = true
  void load()
})

onUnmounted(() => {
  mounted = false
  stopPolling()
})

watch(id, () => {
  stopPolling()
  pollCount = 0
  detail.value = null
  showExtraction.value = false
  void load()
})
</script>
