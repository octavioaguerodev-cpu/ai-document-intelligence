<template>
  <div v-if="cells.length" class="totals">
    <div class="totals-grid">
      <div v-for="cell in cells" :key="cell.key" class="totals-cell">
        <span class="caption">{{ cell.label }}</span>
        <span class="value">{{ cell.value }}</span>
      </div>
    </div>

    <div v-if="difference" class="totals-diff" :class="{ off: difference.negative }">
      <div class="totals-cell">
        <span class="caption">Diferencia</span>
        <span class="value">{{ difference.value }}</span>
      </div>
      <span class="diff-note">
        {{ difference.negative ? 'Los totales no coinciden.' : 'El total cierra.' }}
      </span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

import type { Totals } from '@/api/types'
import { formatAmount } from '@/composables/format'

const props = defineProps<{ totals: Totals }>()

const LABELS: Record<string, string> = {
  net_amount: 'Neto',
  taxes: 'Impuestos',
  discounts: 'Descuentos',
  line_items_total: 'Líneas',
  expected_total: 'Total esperado',
  reported_total: 'Total informado',
}

const cells = computed(() =>
  Object.entries(LABELS)
    .filter(([key]) => props.totals[key] !== undefined && props.totals[key] !== null)
    .map(([key, label]) => ({
      key,
      label,
      value: formatAmount(props.totals[key] ?? null),
    })),
)

const difference = computed(() => {
  const raw = props.totals.difference
  if (raw === undefined || raw === null || raw === '') return null
  return {
    value: formatAmount(raw),
    negative: Math.abs(Number(raw)) > 0.0001,
  }
})
</script>
