<template>
  <router-view />
</template>

<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'

import { useSessionStore } from '@/stores/session'

const router = useRouter()
const session = useSessionStore()

function handleUnauthorized() {
  session.authenticated = false
  void router.push({ name: 'login', query: { next: router.currentRoute.value.fullPath } })
}

onMounted(() => window.addEventListener('di:unauthorized', handleUnauthorized))
onUnmounted(() => window.removeEventListener('di:unauthorized', handleUnauthorized))
</script>
