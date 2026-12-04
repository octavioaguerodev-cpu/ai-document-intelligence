<template>
  <q-page>
    <div class="page-head">
      <div>
        <h1 class="page-title">Documentos</h1>
        <p class="page-sub">Extracción asistida por IA con revisión humana obligatoria.</p>
      </div>
      <q-btn
        class="btn-ghost"
        flat
        no-caps
        icon="refresh"
        label="Actualizar"
        :loading="store.loading"
        @click="store.reload()"
      />
    </div>

    <q-banner v-if="store.error" class="alert error q-mb-md" rounded>
      <template #avatar><q-icon name="error" size="18px" /></template>
      {{ store.error }}
    </q-banner>

    <div class="inbox-grid">
      <q-card class="upload-card">
        <div class="card-pad">
          <div class="section-title">Nueva factura</div>
          <p class="section-sub">
            PDF con capa de texto. Usá facturas sintéticas: no subas datos reales de clientes.
          </p>

          <div
            class="upload-zone"
            role="button"
            tabindex="0"
            aria-label="Seleccionar un PDF"
            @click="fileInput?.click()"
            @keydown.enter.prevent="fileInput?.click()"
            @keydown.space.prevent="fileInput?.click()"
            @dragover.prevent
            @drop.prevent="onDrop"
          >
            <div class="upload-icon">
              <q-icon name="upload_file" size="20px" />
            </div>
            <div class="upload-title">
              {{ selectedFile ? selectedFile.name : 'Seleccionar PDF' }}
            </div>
            <div class="upload-hint">Arrastrá el archivo o hacé clic · máx. 10 MB</div>
          </div>
          <input
            ref="fileInput"
            class="file-input"
            type="file"
            accept=".pdf,application/pdf"
            @change="onFileChange"
          />

          <q-btn
            class="full-width q-mt-md"
            color="primary"
            unelevated
            no-caps
            icon="cloud_upload"
            label="Subir factura"
            :loading="uploading"
            @click="uploadSelected"
          />

          <div class="upload-note">Se procesa en segundo plano y queda en “Para revisar”.</div>
        </div>
      </q-card>

      <div class="stats-strip">
        <div v-for="stat in stats" :key="stat.label" class="stat">
          <div class="stat-label">{{ stat.label }}</div>
          <div class="stat-value">{{ stat.value }}</div>
        </div>
      </div>
    </div>

    <q-card class="table-card">
      <div class="filter-bar">
        <button
          v-for="filter in filters"
          :key="filter.value"
          type="button"
          class="filter"
          :class="{ active: store.status === filter.value }"
          @click="store.setStatus(filter.value)"
        >
          {{ filter.label }}
        </button>
        <span class="table-count">{{ store.total }} documento(s)</span>
      </div>

      <q-table
        class="app-table"
        :rows="store.items"
        :columns="columns"
        :visible-columns="visibleColumns"
        row-key="id"
        flat
        binary-state-sort
        :loading="store.loading"
        :rows-per-page-options="[10, 20, 50]"
        rows-per-page-label="Filas por página"
        loading-label="Cargando…"
        :pagination-label="paginationLabel"
        v-model:pagination="pagination"
        @request="onRequest"
        @row-click="onRowClick"
      >
        <template #body-cell-file="props">
          <q-td :props="props">
            <span class="file-cell">{{ props.row.original_filename }}</span>
            <span v-if="props.row.needs_ocr" class="mini-tag">sin texto</span>
          </q-td>
        </template>

        <template #body-cell-supplier="props">
          <q-td :props="props">{{ props.row.supplier_name || '—' }}</q-td>
        </template>

        <template #body-cell-invoice="props">
          <q-td :props="props"><span class="mono">{{ props.row.invoice_number || '—' }}</span></q-td>
        </template>

        <template #body-cell-total="props">
          <q-td :props="props" class="text-right">
            <span class="mono">{{ formatAmount(props.row.total_amount, props.row.currency) }}</span>
          </q-td>
        </template>

        <template #body-cell-status="props">
          <q-td :props="props"><StatusChip :status="props.row.status" /></q-td>
        </template>

        <template #body-cell-flags="props">
          <q-td :props="props">
            <span v-if="props.row.errors" class="flag-count error">
              <span class="dot"></span>{{ props.row.errors }} err
            </span>
            <span v-if="props.row.warnings" class="flag-count warning">
              <span class="dot"></span>{{ props.row.warnings }} warn
            </span>
            <span v-if="!props.row.errors && !props.row.warnings" class="muted">—</span>
          </q-td>
        </template>

        <template #body-cell-uploaded="props">
          <q-td :props="props"><span class="muted">{{ formatDateTime(props.row.uploaded_at) }}</span></q-td>
        </template>

        <template #no-data>
          <div class="full-width row flex-center q-pa-lg muted">
            No hay documentos con este filtro.
          </div>
        </template>
      </q-table>
    </q-card>
  </q-page>
</template>

<script setup lang="ts">
import type { QTableProps } from 'quasar'
import { useQuasar } from 'quasar'
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import type { DocumentSummary } from '@/api/types'
import { api } from '@/api/client'
import { errorMessage } from '@/api/errors'
import StatusChip from '@/components/StatusChip.vue'
import { formatAmount, formatDateTime } from '@/composables/format'
import { useInboxStore } from '@/stores/inbox'

const $q = useQuasar()
const router = useRouter()
const store = useInboxStore()

const uploading = ref(false)
const selectedFile = ref<File | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)

const columns = [
  { name: 'file', label: 'Archivo', field: 'original_filename', align: 'left', sortable: false },
  { name: 'supplier', label: 'Proveedor', field: 'supplier_name', align: 'left' },
  { name: 'invoice', label: 'Comprobante', field: 'invoice_number', align: 'left' },
  { name: 'total', label: 'Total', field: 'total_amount', align: 'right' },
  { name: 'status', label: 'Estado', field: 'status', align: 'left' },
  { name: 'flags', label: 'Flags', field: 'errors', align: 'left' },
  { name: 'uploaded', label: 'Subido', field: 'uploaded_at', align: 'left' },
] satisfies QTableProps['columns']

const visibleColumns = computed(() =>
  $q.screen.lt.sm
    ? ['file', 'status']
    : ['file', 'supplier', 'invoice', 'total', 'status', 'flags', 'uploaded'],
)

const filters = [
  { label: 'Todos', value: '' },
  { label: 'Para revisar', value: 'needs_review' },
  { label: 'Procesando', value: 'processing' },
  { label: 'Aprobados', value: 'approved' },
  { label: 'Rechazados', value: 'rejected' },
  { label: 'Fallidos', value: 'failed' },
]

const stats = computed(() => [
  { label: 'Total', value: store.countsTotal },
  { label: 'Para revisar', value: store.counts.needs_review ?? 0 },
  { label: 'Aprobados', value: store.counts.approved ?? 0 },
  {
    label: 'Con problemas',
    value: (store.counts.failed ?? 0) + (store.counts.rejected ?? 0),
  },
])

function paginationLabel(first: number, last: number, total: number): string {
  return `${first}–${last} de ${total}`
}

const pagination = ref<NonNullable<QTableProps['pagination']>>({
  page: 1,
  rowsPerPage: 20,
  rowsNumber: 0,
})

async function onRequest(request: { pagination: { page: number; rowsPerPage: number } }) {
  const { page, rowsPerPage } = request.pagination
  if (page === store.page && rowsPerPage === store.rowsPerPage && store.items.length) return
  pagination.value = { page, rowsPerPage, rowsNumber: store.total }
  await store.setPage(page, rowsPerPage)
  pagination.value.rowsNumber = store.total
}

function onRowClick(_event: Event, row: DocumentSummary) {
  void router.push({ name: 'review', params: { id: row.id } })
}

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  selectedFile.value = input.files?.[0] ?? null
}

function onDrop(event: DragEvent) {
  const file = event.dataTransfer?.files?.[0]
  if (file) selectedFile.value = file
}

async function uploadSelected() {
  if (!selectedFile.value) {
    $q.notify({ type: 'warning', message: 'Seleccioná un PDF primero.' })
    return
  }
  uploading.value = true
  try {
    const result = await api.uploadDocument(selectedFile.value)
    $q.notify({
      type: 'positive',
      message: result.duplicate ? 'Ese PDF ya estaba cargado.' : 'Documento subido. Procesando…',
    })
    selectedFile.value = null
    if (fileInput.value) fileInput.value.value = ''
    await store.fetchCounts()
    await router.push({ name: 'review', params: { id: result.id } })
  } catch (error) {
    $q.notify({ type: 'negative', message: errorMessage(error) })
  } finally {
    uploading.value = false
  }
}

onMounted(() => {
  void store.fetch()
  void store.fetchCounts()
})

watch(
  () => store.total,
  (total) => {
    pagination.value.rowsNumber = total
  },
)
</script>
