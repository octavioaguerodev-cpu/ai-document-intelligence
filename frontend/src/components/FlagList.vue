<template>
  <div>
    <div v-for="(flag, index) in flags" :key="`${flag.code}-${index}`" class="flag-row" :class="flag.severity">
      <div class="row items-center q-gutter-xs">
        <q-icon :name="severityIcon(flag.severity)" size="16px" />
        <span class="mono text-caption">{{ flag.code }}</span>
        <q-badge v-if="flag.blocking" color="negative" outline>bloqueante</q-badge>
        <q-badge v-if="flag.field" outline color="grey-7">{{ flag.field }}</q-badge>
      </div>
      <div class="text-body2 q-mt-xs">{{ flag.message }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { severityIcon } from '@/composables/format'
import type { Flag } from '@/api/types'

defineProps<{ flags: Flag[] }>()
</script>
