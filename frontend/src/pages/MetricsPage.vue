<template>
  <q-page class="q-pa-md">
    <div class="row items-center q-gutter-sm q-mb-md">
      <div>
        <div class="text-h5">Métricas y evaluación</div>
        <div class="text-caption text-grey-7">
          Operación del MVP y resultados del dataset sintético.
        </div>
      </div>
      <q-space />
      <q-btn v-if="!DEMO_MODE" outline icon="download" label="CSV" href="/api/export.csv" />
      <q-btn v-if="!DEMO_MODE" outline icon="download" label="JSON" href="/api/export.json" />
    </div>

    <q-banner v-if="error" class="bg-red-1 text-red-9 q-mb-md" rounded>
      <template #avatar><q-icon name="error" /></template>
      {{ error }}
    </q-banner>

    <div v-if="loading" class="row justify-center q-pa-xl">
      <q-spinner size="42px" color="primary" />
    </div>

    <template v-else-if="metrics">
      <div class="row q-col-gutter-sm q-mb-md">
        <div v-for="card in cards" :key="card.label" class="col-6 col-sm-4 col-md-2">
          <q-card flat bordered>
            <q-card-section class="q-py-sm">
              <div class="row items-center q-gutter-xs text-caption text-grey-7">
                <q-icon :name="card.icon" size="16px" :color="card.color" />
                <span>{{ card.label }}</span>
              </div>
              <div class="text-h6">{{ card.value }}</div>
            </q-card-section>
          </q-card>
        </div>
      </div>

      <q-card v-if="!evaluation" flat bordered>
        <q-card-section>
          <div class="text-subtitle1">Sin reporte de evaluación</div>
          <p class="text-grey-7 q-mb-sm">Generá el dataset y corré la evaluación:</p>
          <pre class="mono bg-grey-9 text-white q-pa-md" style="border-radius: 8px">python -m scripts.generate_dataset
python -m scripts.run_eval --split holdout</pre>
        </q-card-section>
      </q-card>

      <q-card v-else flat bordered class="q-mb-md">
        <q-card-section class="row items-center justify-between">
          <div class="text-subtitle1">Evaluación del modelo</div>
          <div class="row q-gutter-xs">
            <q-chip dense square>{{ evaluation.provider }} / {{ evaluation.model }}</q-chip>
            <q-chip dense square color="primary" text-color="white">split {{ evaluation.split }}</q-chip>
          </div>
        </q-card-section>
        <q-card-section class="q-pt-none">
          <div class="row q-col-gutter-sm q-mb-md">
            <div v-for="item in evalStats" :key="item.label" class="col-6 col-sm-4 col-md-2">
              <div class="totals-cell">
                <span class="caption">{{ item.label }}</span>
                <span class="value">{{ item.value }}</span>
              </div>
            </div>
          </div>

          <q-table
            dense
            flat
            :rows="evaluation.fields"
            :columns="fieldColumns"
            row-key="field"
            :pagination="{ rowsPerPage: 0 }"
            hide-pagination
          >
            <template #body-cell-field="props">
              <q-td :props="props"><span class="mono">{{ props.row.field }}</span></q-td>
            </template>
            <template #body-cell-accuracy="props">
              <q-td :props="props" class="text-right text-weight-medium">
                {{ formatPercent(props.row.accuracy) }}
              </q-td>
            </template>
            <template #body-cell-missing="props">
              <q-td :props="props" class="text-right">
                {{ props.row.missing_correct }}/{{ props.row.missing_total }}
              </q-td>
            </template>
            <template #body-cell-hallucinated="props">
              <q-td :props="props" class="text-right">
                <q-badge v-if="props.row.hallucinated" color="negative">
                  {{ props.row.hallucinated }}
                </q-badge>
                <span v-else>0</span>
              </q-td>
            </template>
          </q-table>

          <div class="text-caption text-grey-7 q-mt-sm">
            Dataset: {{ evaluation.dataset.total }} documentos ({{ evaluation.dataset.dev }} dev /
            {{ evaluation.dataset.holdout }} holdout). Reporte generado el
            {{ formatDateTime(evaluation.generated_at) }}. El tamaño muestral es chico: un error mueve
            varios puntos porcentuales.
          </div>
        </q-card-section>
      </q-card>

      <q-card v-if="failures.length" flat bordered class="q-mb-md">
        <q-card-section>
          <div class="text-subtitle1">Fallos representativos</div>
          <q-markup-table dense flat class="q-mt-sm">
            <thead>
              <tr>
                <th class="text-left">Documento</th>
                <th class="text-left">Campo</th>
                <th class="text-left">Esperado</th>
                <th class="text-left">Extraído</th>
                <th class="text-left">Etiqueta</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(failure, index) in failures.slice(0, 15)" :key="index">
                <td>{{ failure.document }}</td>
                <td class="mono">{{ failure.field }}</td>
                <td>{{ failure.expected ?? '—' }}</td>
                <td>{{ failure.predicted ?? 'null' }}</td>
                <td class="text-grey-7">{{ failure.tag }}</td>
              </tr>
            </tbody>
          </q-markup-table>
        </q-card-section>
      </q-card>

      <q-card v-if="operational" flat bordered>
        <q-card-section>
          <div class="text-subtitle1">Señales operativas</div>
        </q-card-section>
        <q-card-section class="q-pt-none row q-col-gutter-md">
          <div class="col-12 col-md-6">
            <div class="field-label q-mb-sm">Flags más frecuentes</div>
            <q-markup-table v-if="Object.keys(operational.flags_by_code).length" dense flat>
              <thead>
                <tr><th class="text-left">Código</th><th class="text-right">Veces</th></tr>
              </thead>
              <tbody>
                <tr v-for="(count, code) in operational.flags_by_code" :key="code">
                  <td class="mono">{{ code }}</td>
                  <td class="text-right">{{ count }}</td>
                </tr>
              </tbody>
            </q-markup-table>
            <div v-else class="text-grey-6">Todavía no hay flags registrados.</div>
          </div>
          <div class="col-12 col-md-6">
            <div class="field-label q-mb-sm">Salud del pipeline</div>
            <q-markup-table dense flat>
              <tbody>
                <tr><td>Extracciones</td><td class="text-right">{{ operational.extractions_total }}</td></tr>
                <tr><td>Schema válido</td><td class="text-right">{{ formatPercent(operational.schema_valid_rate) }}</td></tr>
                <tr><td>Con correcciones humanas</td><td class="text-right">{{ operational.documents_with_corrections }}</td></tr>
                <tr><td>Latencia p95</td><td class="text-right">{{ operational.latency_ms_p95 }} ms</td></tr>
                <tr><td>Proveedor</td><td class="text-right">{{ metrics.provider.name }}</td></tr>
              </tbody>
            </q-markup-table>
          </div>
        </q-card-section>
      </q-card>
    </template>
  </q-page>
</template>

<script setup lang="ts">
import type { QTableProps } from 'quasar'
import { computed, onMounted, ref } from 'vue'

import { api, DEMO_MODE } from '@/api/client'
import { errorMessage } from '@/api/errors'
import type { MetricsResponse } from '@/api/types'
import { formatDateTime, formatPercent } from '@/composables/format'

const metrics = ref<MetricsResponse | null>(null)
const loading = ref(true)
const error = ref('')

const operational = computed(() => metrics.value?.operational ?? null)
const evaluation = computed(() => metrics.value?.evaluation ?? null)
const failures = computed(() => evaluation.value?.failures ?? [])

const cards = computed(() => {
  const op = operational.value
  if (!op) return []
  return [
    { label: 'Documentos', value: String(op.documents_total), icon: 'folder', color: 'primary' },
    {
      label: 'Para revisar',
      value: String(op.documents_by_status.needs_review ?? 0),
      icon: 'rate_review',
      color: 'warning',
    },
    {
      label: 'Aprobados',
      value: String(op.documents_by_status.approved ?? 0),
      icon: 'check_circle',
      color: 'positive',
    },
    { label: 'Latencia p50', value: `${op.latency_ms_p50} ms`, icon: 'speed', color: 'info' },
    { label: 'Costo acumulado', value: `$${op.cost_usd_total}`, icon: 'paid', color: 'grey-7' },
    {
      label: 'Schema válido',
      value: formatPercent(op.schema_valid_rate),
      icon: 'verified',
      color: 'teal',
    },
  ]
})

const evalStats = computed(() => {
  const summary = evaluation.value?.summary
  if (!summary) return []
  return [
    { label: 'Schema válido', value: formatPercent(summary.schema_valid_rate) },
    { label: 'Exactitud por campo', value: formatPercent(summary.field_accuracy) },
    {
      label: 'Documentos 100%',
      value: `${summary.documents_fully_correct}/${summary.documents}`,
    },
    { label: 'Inventados', value: formatPercent(summary.hallucination_rate) },
    { label: 'Faltantes detectados', value: formatPercent(summary.missing_detection_rate) },
    { label: 'Latencia p95', value: `${summary.p95_latency_ms} ms` },
  ]
})

const fieldColumns = [
  { name: 'field', label: 'Campo', field: 'field', align: 'left' },
  { name: 'expected', label: 'GT', field: 'expected_present', align: 'right' },
  { name: 'correct', label: 'OK', field: 'correct', align: 'right' },
  { name: 'accuracy', label: 'Exactitud', field: 'accuracy', align: 'right' },
  { name: 'missing', label: 'Faltantes OK', field: 'missing_total', align: 'right' },
  { name: 'hallucinated', label: 'Inventados', field: 'hallucinated', align: 'right' },
] satisfies QTableProps['columns']

onMounted(async () => {
  try {
    metrics.value = await api.getMetrics()
  } catch (error_) {
    error.value = errorMessage(error_)
  } finally {
    loading.value = false
  }
})
</script>
