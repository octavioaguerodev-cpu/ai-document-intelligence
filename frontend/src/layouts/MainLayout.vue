<template>
  <q-layout view="hHh lpR fFf">
    <q-header class="app-header" :elevated="false">
      <q-toolbar class="app-toolbar">
        <q-btn flat dense round icon="menu" class="lt-md header-icon" aria-label="Abrir menú" @click="drawer = !drawer" />

        <router-link to="/" class="brand">
          <span class="brand-mark">DI</span>
          <span class="brand-copy">
            <span class="brand-name">AI Document Intelligence</span>
            <span class="brand-sub">Revisión de facturas</span>
          </span>
        </router-link>

        <q-tabs shrink class="app-tabs gt-sm q-ml-xl" no-caps>
          <q-route-tab to="/" exact label="Documentos" />
          <q-route-tab to="/metrics" label="Métricas" />
        </q-tabs>

        <q-space />

        <span class="provider-chip gt-xs">
          <span class="provider-dot"></span>
          {{ provider }}
        </span>

        <q-btn
          flat
          round
          dense
          class="header-icon"
          aria-label="Cambiar tema"
          :icon="$q.dark.isActive ? 'light_mode' : 'dark_mode'"
          @click="toggleDark"
        >
          <q-tooltip>Tema</q-tooltip>
        </q-btn>
        <q-btn
          v-if="session.required"
          flat
          round
          dense
          class="header-icon"
          aria-label="Salir"
          icon="logout"
          @click="logout"
        >
          <q-tooltip>Salir</q-tooltip>
        </q-btn>
      </q-toolbar>
    </q-header>

    <q-drawer v-model="drawer" show-if-above :width="228" :breakpoint="900" class="app-drawer">
      <div class="drawer-inner">
        <q-list class="drawer-list">
          <q-item-label header>Revisión</q-item-label>
          <q-item clickable :to="{ name: 'inbox' }" exact v-close-popup class="drawer-item">
            <q-item-section avatar><q-icon name="inbox" size="19px" /></q-item-section>
            <q-item-section>Documentos</q-item-section>
          </q-item>
          <q-item clickable :to="{ name: 'metrics' }" v-close-popup class="drawer-item">
            <q-item-section avatar><q-icon name="monitoring" size="19px" /></q-item-section>
            <q-item-section>Métricas</q-item-section>
          </q-item>

          <q-separator spaced class="drawer-sep" />
          <q-item-label header>API</q-item-label>
          <q-item clickable tag="a" href="/api/docs" target="_blank" rel="noopener" class="drawer-item">
            <q-item-section avatar><q-icon name="api" size="19px" /></q-item-section>
            <q-item-section>OpenAPI</q-item-section>
          </q-item>
        </q-list>

        <div class="drawer-footer">
          <div class="drawer-user">{{ session.reviewer }}</div>
          <div>{{ provider }}</div>
        </div>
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

import { api } from '@/api/client'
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
