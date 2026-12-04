<template>
  <div class="login-shell">
    <q-card class="login-card">
      <q-card-section>
        <div class="login-brand">
          <span class="brand-mark">DI</span>
          <div>
            <div class="login-title">AI Document Intelligence</div>
            <div class="login-sub">Revisión de facturas</div>
          </div>
        </div>
        <p class="login-hint">
          Ingresá el token configurado en <span class="mono">DI_AUTH_TOKEN</span>.
        </p>
      </q-card-section>
      <q-card-section>
        <q-banner v-if="error" class="alert error q-mb-md" dense rounded>
          {{ error }}
        </q-banner>
        <q-form @submit.prevent="submit">
          <q-input v-model="token" type="password" outlined dense label="Token" autofocus />
          <q-btn
            type="submit"
            color="primary"
            class="full-width q-mt-md"
            label="Ingresar"
            :loading="loading"
          />
        </q-form>
      </q-card-section>
    </q-card>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { errorMessage } from '@/api/errors'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const route = useRoute()
const router = useRouter()

const token = ref('')
const loading = ref(false)
const error = ref('')

async function submit() {
  if (!token.value.trim()) return
  loading.value = true
  error.value = ''
  try {
    await session.login(token.value.trim())
    const next = typeof route.query.next === 'string' ? route.query.next : '/'
    await router.replace(next)
  } catch (error_) {
    error.value = errorMessage(error_)
  } finally {
    loading.value = false
  }
}
</script>
