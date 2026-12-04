<template>
  <span class="status-pill" :class="status">
    <span class="dot"></span>{{ label }}
  </span>
</template>

<script setup lang="ts">
import { computed } from 'vue'

import { statusMeta } from '@/composables/format'

const props = defineProps<{ status: string }>()
const label = computed(() => statusMeta(props.status).label)
</script>
