<template>
  <q-page class="q-pa-md">
    <div class="row items-center q-gutter-sm q-mb-md">
      <div>
        <div class="text-h5">Documentos</div>
        <div class="text-caption text-grey-7">Extracción asistida por IA con revisión humana obligatoria.</div>
      </div>
      <q-space />
      <q-btn outline icon="refresh" label="Actualizar" :loading="store.loading" @click="store.reload()" />
    </div>

    <q-banner v-if="DEMO_MODE" class="bg-indigo-1 text-indigo-9 q-mb-md" rounded dense>
      <template #avatar><q-icon name="science" /></template>
      Demo estática con datos sintéticos. Las acciones se simulan en el navegador; el backend real
      no está corriendo.
    </q-banner>

    <q-banner v-if="store.error" class="bg-red-1 text-red-9 q-mb-md" rounded>
      <template #avatar><q-icon name="error" /></template>
      {{ store.error }}
    </q-banner>

    <div class="row q-col-gutter-md q-mb-md">
      <div class="col-12 col-md-5">
        <q-card flat bordered class="fit">
          <q-card-section>
            <div class="text-subtitle1">Subir factura</div>
            <div class="text-caption text-grey-7">
              PDF con capa de texto. Usá facturas sintéticas: no subas datos reales de clientes.
            </div>
          </q-card-section>
          <q-card-section class="q-pt-none">
            <template v-if="DEMO_MODE">
              <q-file
                v-model="demoFile"
                outlined
                dense
                accept=".pdf,application/pdf"
                label="Elegir un PDF"
                :disable="uploading"
              />
              <q-btn
                class="full-width q-mt-sm"
                color="primary"
                unelevated
                icon="upload_file"
                label="Subir (demo)"
                :loading="uploading"
                :disable="!demoFile"
                @click="uploadDemo"
              />
            </template>
            <q-uploader
              v-else
              url="/api/documents"
              method="POST"
              field-name="file"
              accept=".pdf,application/pdf"
              auto-upload
              with-credentials
              flat
              bordered
              color="primary"
              class="full-width"
              label="Seleccionar PDF"
              :disable="uploading"
              @added="uploading = true"
              @uploaded="onUploaded"
              @failed="onFailed"
            />
            <div class="text-caption text-grey-6 q-mt-sm">
              El documento se procesa en segundo plano y queda en “Para revisar”.
            </div>
          </q-card-section>
        </q-card>
      </div>

      <div class="col-12 col-md-7">
        <div class="row q-col-gutter-sm">
          <div v-for="stat in stats" :key="stat.label" class="col-6 col-sm">
            <q-card flat bordered>
              <q-card-section class="q-py-sm">
                <div class="row items-center q-gutter-xs text-caption text-grey-7">
                  <q-icon :name="stat.icon" size="16px" :color="stat.color" />
                  <span>{{ stat.label }}</span>
                </div>
                <div class="text-h6">{{ stat.value }}</div>
              </q-card-section>
            </q-card>
          </div>
        </div>
      </div>
    </div>

    <q-card flat bordered>
      <q-card-section class="row items-center q-gutter-sm">
        <q-chip
          v-for="filter in filters"
          :key="filter.value"
          clickable
          dense
          :color="store.status === filter.value ? 'primary' : 'grey-3'"
          :text-color="store.status === filter.value ? 'white' : 'grey-9'"
          @click="store.setStatus(filter.value)"
        >
          {{ filter.label }}
        </q-chip>
        <q-space />
        <span class="text-caption text-grey-7">{{ store.total }} documento(s)</span>
      </q-card-section>

      <q-table
        :rows="store.items"
        :columns="columns"
        row-key="id"
        flat
        binary-state-sort
        :loading="store.loading"
        :rows-per-page-options="[10, 20, 50]"
        v-model:pagination="pagination"
        @request="onRequest"
        @row-click="onRowClick"
        :grid="$q.screen.lt.sm"
      >
        <template #body-cell-file="props">
          <q-td :props="props">
            <div class="row items-center q-gutter-xs">
              <span class="text-weight-medium">{{ props.row.original_filename }}</span>
              <q-badge v-if="props.row.needs_ocr" color="orange" text-color="white">sin texto</q-badge>
            </div>
          </q-td>
        </template>

        <template #body-cell-total="props">
          <q-td :props="props" class="text-right">
            {{ formatAmount(props.row.total_amount, props.row.currency) }}
          </q-td>
        </template>

        <template #body-cell-status="props">
          <q-td :props="props"><StatusChip :status="props.row.status" /></q-td>
        </template>

        <template #body-cell-flags="props">
          <q-td :props="props">
            <div class="row q-gutter-xs">
              <q-badge v-if="props.row.errors" color="red-1" text-color="red-9">
                {{ props.row.errors }} err
              </q-badge>
              <q-badge v-if="props.row.warnings" color="orange-1" text-color="orange-9">
                {{ props.row.warnings }} warn
              </q-badge>
              <span v-if="!props.row.errors && !props.row.warnings" class="text-grey-5">—</span>
            </div>
          </q-td>
        </template>

        <template #body-cell-uploaded="props">
          <q-td :props="props" class="text-caption text-grey-7">
            {{ formatDateTime(props.row.uploaded_at) }}
          </q-td>
        </template>

        <template #no-data>
          <div class="full-width row flex-center q-pa-lg text-grey-6">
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

import { api, DEMO_MODE } from '@/api/client'
import { errorMessage } from '@/api/errors'
import type { DocumentSummary } from '@/api/types'
import StatusChip from '@/components/StatusChip.vue'
import { formatAmount, formatDateTime } from '@/composables/format'
import { useInboxStore } from '@/stores/inbox'

const $q = useQuasar()
const router = useRouter()
const store = useInboxStore()

const uploading = ref(false)
const demoFile = ref<File | null>(null)

const columns = [
  { name: 'file', label: 'Archivo', field: 'original_filename', align: 'left', sortable: false },
  { name: 'supplier', label: 'Proveedor', field: 'supplier_name', align: 'left' },
  { name: 'invoice', label: 'Comprobante', field: 'invoice_number', align: 'left' },
  { name: 'total', label: 'Total', field: 'total_amount', align: 'right' },
  { name: 'status', label: 'Estado', field: 'status', align: 'left' },
  { name: 'flags', label: 'Flags', field: 'errors', align: 'left' },
  { name: 'uploaded', label: 'Subido', field: 'uploaded_at', align: 'left' },
] satisfies QTableProps['columns']

const filters = [
  { label: 'Todos', value: '' },
  { label: 'Para revisar', value: 'needs_review' },
  { label: 'Procesando', value: 'processing' },
  { label: 'Aprobados', value: 'approved' },
  { label: 'Rechazados', value: 'rejected' },
  { label: 'Fallidos', value: 'failed' },
]

const stats = computed(() => [
  { label: 'Documentos', value: store.countsTotal, icon: 'folder', color: 'primary' },
  { label: 'Para revisar', value: store.counts.needs_review ?? 0, icon: 'rate_review', color: 'warning' },
  { label: 'Aprobados', value: store.counts.approved ?? 0, icon: 'check_circle', color: 'positive' },
  {
    label: 'Fallidos / rechazados',
    value: (store.counts.failed ?? 0) + (store.counts.rejected ?? 0),
    icon: 'error',
    color: 'negative',
  },
])

const pagination = ref<NonNullable<QTableProps['pagination']>>({
  page: 1,
  rowsPerPage: 20,
  rowsNumber: 0,
})

async function onRequest(request: { pagination: { page: number; rowsPerPage: number } }) {
  const { page, rowsPerPage } = request.pagination
  // QTable may emit an initial request after our explicit first load.
  if (page === store.page && rowsPerPage === store.rowsPerPage && store.items.length) return
  pagination.value = { page, rowsPerPage, rowsNumber: store.total }
  await store.setPage(page, rowsPerPage)
  pagination.value.rowsNumber = store.total
}

function onRowClick(_event: Event, row: DocumentSummary) {
  void router.push({ name: 'review', params: { id: row.id } })
}

interface UploaderPayload {
  files: readonly File[]
  xhr: XMLHttpRequest
}

async function onUploaded(info: UploaderPayload) {
  uploading.value = false
  try {
    const body = JSON.parse(info.xhr.responseText) as { id: string; duplicate?: boolean }
    $q.notify({
      type: 'positive',
      message: body.duplicate ? 'Ese PDF ya estaba cargado.' : 'Documento subido. Procesando…',
    })
    await store.fetchCounts()
    await router.push({ name: 'review', params: { id: body.id } })
  } catch {
    $q.notify({ type: 'negative', message: 'La respuesta del servidor no fue válida.' })
  }
}

function onFailed(info: UploaderPayload) {
  uploading.value = false
  $q.notify({ type: 'negative', message: uploadErrorMessage(info.xhr) })
}

function uploadErrorMessage(xhr?: XMLHttpRequest): string {
  if (!xhr) return 'No se pudo subir el archivo.'
  try {
    const body = JSON.parse(xhr.responseText) as { detail?: unknown }
    const detail = body.detail
    if (typeof detail === 'string') return detail
    if (detail && typeof detail === 'object') {
      const record = detail as Record<string, unknown>
      if (typeof record.message === 'string') return record.message
    }
  } catch {
    // Fall through to the HTTP status message.
  }
  return `La subida falló (HTTP ${xhr.status}).`
}

async function uploadDemo() {
  if (!demoFile.value) return
  uploading.value = true
  try {
    const result = await api.uploadDocument(demoFile.value)
    $q.notify({ type: 'positive', message: 'Documento simulado. Procesando…' })
    await store.fetch()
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
