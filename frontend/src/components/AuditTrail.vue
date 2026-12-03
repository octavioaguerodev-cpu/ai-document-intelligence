<template>
  <q-expansion-item icon="history" :label="`Historial de auditoría (${events.length})`">
    <q-markup-table dense flat>
      <thead>
        <tr>
          <th class="text-left">Evento</th>
          <th class="text-left">Actor</th>
          <th class="text-left">Cuándo</th>
          <th class="text-left">Detalle</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(event, index) in events" :key="index">
          <td class="mono text-caption">{{ event.event_type }}</td>
          <td>{{ event.actor }}</td>
          <td class="text-caption">{{ formatDateTime(event.created_at) }}</td>
          <td class="text-caption text-grey-7">{{ details(event.details) }}</td>
        </tr>
      </tbody>
    </q-markup-table>
  </q-expansion-item>
</template>

<script setup lang="ts">
import type { AuditEvent } from '@/api/types'
import { formatDateTime } from '@/composables/format'

defineProps<{ events: AuditEvent[] }>()

function details(value: Record<string, unknown>): string {
  const text = JSON.stringify(value ?? {})
  return text.length > 140 ? `${text.slice(0, 140)}…` : text
}
</script>
