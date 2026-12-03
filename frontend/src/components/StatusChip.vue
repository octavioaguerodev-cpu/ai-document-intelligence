<template>
  <q-chip
    dense
    square
    :color="meta.color"
    :text-color="meta.textColor"
    :icon="meta.icon"
    :label="meta.label"
    class="text-caption"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'

import { statusMeta } from '@/composables/format'

const props = defineProps<{ status: string }>()
const meta = computed(() => statusMeta(props.status))
</script>
