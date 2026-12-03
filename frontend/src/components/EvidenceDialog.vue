<template>
  <q-dialog :model-value="modelValue" @update:model-value="emit('update:modelValue', $event)">
    <q-card style="width: 90vw; max-width: 960px">
      <q-card-section class="row items-center justify-between">
        <div>
          <div class="text-subtitle1">Evidencia en el documento</div>
          <div class="text-caption text-grey-7 mono">{{ field }}</div>
        </div>
        <q-btn flat round dense icon="close" v-close-popup />
      </q-card-section>
      <q-card-section class="q-pt-none">
        <blockquote v-if="excerpt" class="mono text-caption q-my-sm">{{ excerpt }}</blockquote>
        <img v-if="url" :src="url" class="evidence-thumb" alt="Página con la evidencia resaltada" />
        <div v-else class="text-grey-6">No hay una página asociada a este campo.</div>
      </q-card-section>
    </q-card>
  </q-dialog>
</template>

<script setup lang="ts">
defineProps<{
  modelValue: boolean
  field: string
  url: string
  excerpt: string
}>()

const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()
</script>
