<template>
  <q-layout view="hHh lpR fFf">
    <q-header elevated class="bg-primary text-white">
      <q-toolbar>
        <q-btn flat dense round icon="menu" class="lt-md" @click="drawer = !drawer" />
        <q-toolbar-title class="row items-center no-wrap">
          <span class="text-weight-bold">AI Document Intelligence</span>
          <q-badge color="white" text-color="primary" class="q-ml-sm">SPA</q-badge>
          <q-badge v-if="DEMO_MODE" color="orange" text-color="white" class="q-ml-xs">DEMO</q-badge>
        </q-toolbar-title>

        <q-tabs shrink class="gt-sm" no-caps>
          <q-route-tab to="/" exact label="Documentos" />
          <q-route-tab to="/metrics" label="Métricas" />
        </q-tabs>

        <q-space />

        <q-chip dense square color="white" text-color="primary" icon="memory" class="gt-xs">
          {{ provider }}
        </q-chip>
        <q-btn flat round dense :icon="$q.dark.isActive ? 'light_mode' : 'dark_mode'" @click="toggleDark">
          <q-tooltip>Tema</q-tooltip>
        </q-btn>
        <q-btn v-if="session.required" flat round dense icon="logout" @click="logout">
          <q-tooltip>Salir</q-tooltip>
        </q-btn>
      </q-toolbar>
    </q-header>

    <q-drawer v-model="drawer" show-if-above :width="235" :breakpoint="900" class="bg-grey-1">
      <q-list padding>
        <q-item-label header>Revisión</q-item-label>
        <q-item clickable :to="{ name: 'inbox' }" exact v-close-popup>
          <q-item-section avatar><q-icon name="inbox" /></q-item-section>
          <q-item-section>Documentos</q-item-section>
        </q-item>
        <q-item clickable :to="{ name: 'metrics' }" v-close-popup>
          <q-item-section avatar><q-icon name="monitoring" /></q-item-section>
          <q-item-section>Métricas</q-item-section>
        </q-item>

        <q-separator v-if="!DEMO_MODE" spaced />
        <q-item-label v-if="!DEMO_MODE" header>Puentes</q-item-label>
        <q-item v-if="!DEMO_MODE" clickable tag="a" href="/" target="_self">
          <q-item-section avatar><q-icon name="web" /></q-item-section>
          <q-item-section>UI clásica (Jinja)</q-item-section>
        </q-item>
        <q-item v-if="!DEMO_MODE" clickable tag="a" href="/api/docs" target="_blank" rel="noopener">
          <q-item-section avatar><q-icon name="api" /></q-item-section>
          <q-item-section>API / OpenAPI</q-item-section>
        </q-item>
      </q-list>

      <div class="absolute-bottom q-pa-md text-caption drawer-caption">
        <div v-if="session.reviewer">Revisor: {{ session.reviewer }}</div>
        <div>{{ provider }}</div>
      </div>
    </q-drawer>

    <q-page-container>
      <router-view />
    </q-page-container>
  </q-layout>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { api, DEMO_MODE } from '@/api/client'
import { useSessionStore } from '@/stores/session'

const $q = useQuasar()
const router = useRouter()
const session = useSessionStore()

const drawer = ref(false)
const provider = ref('……')

const savedTheme = localStorage.getItem('di-dark')
if (savedTheme === '1') $q.dark.set(true)
else if (savedTheme === '0') $q.dark.set(false)

watch(
  () => $q.dark.isActive,
  (isActive) => localStorage.setItem('di-dark', isActive ? '1' : '0'),
)

function toggleDark() {
  $q.dark.toggle()
}

async function logout() {
  try {
    await session.logout()
  } finally {
    await router.push({ name: 'login' })
  }
}

onMounted(async () => {
  try {
    const health = await api.health()
    provider.value = health.provider
  } catch {
    provider.value = 'sin conexión'
  }
})
</script>
