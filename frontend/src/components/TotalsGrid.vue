<template>
  <q-card v-if="cells.length" flat bordered class="q-pa-sm">
    <div class="row q-col-gutter-sm">
      <div v-for="cell in cells" :key="cell.key" class="col-6 col-sm-4">
        <div class="totals-cell" :class="{ negative: cell.negative }">
          <span class="caption">{{ cell.label }}</span>
          <span class="value">{{ cell.value }}</span>
        </div>
      </div>
    </div>
  </q-card>
</template>

<script setup lang="ts">
import { computed } from 'vue'

import { formatAmount } from '@/composables/format'
import type { Totals } from '@/api/types'

const props = defineProps<{ totals: Totals }>()

const LABELS: Record<string, string> = {
  net_amount: 'Neto',
  taxes: 'Impuestos',
  discounts: 'Descuentos',
  line_items_total: 'Líneas',
  expected_total: 'Total esperado',
  reported_total: 'Total informado',
  difference: 'Diferencia',
}

const cells = computed(() =>
  Object.entries(LABELS)
    .filter(([key]) => props.totals[key] !== undefined && props.totals[key] !== null)
    .map(([key, label]) => {
      const raw = props.totals[key] ?? null
      const negative =
        key === 'difference' && raw !== null && raw !== '' && Math.abs(Number(raw)) > 0.0001
      return {
        key,
        label,
        value: formatAmount(raw),
        negative,
      }
    }),
)
</script>
