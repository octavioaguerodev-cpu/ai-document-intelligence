<template>
  <div class="flag-list">
    <div
      v-for="(flag, index) in flags"
      :key="`${flag.code}-${index}`"
      class="flag-row"
      :class="flag.severity"
    >
      <div class="flag-head">
        <q-icon :name="severityIcon(flag.severity)" size="15px" />
        <span class="flag-code">{{ flag.code }}</span>
        <span v-if="flag.blocking" class="mini-tag danger">bloqueante</span>
        <span v-if="flag.field" class="flag-field">{{ flag.field }}</span>
      </div>
      <div class="flag-message">{{ flag.message }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { Flag } from '@/api/types'
import { severityIcon } from '@/composables/format'

defineProps<{ flags: Flag[] }>()
</script>
