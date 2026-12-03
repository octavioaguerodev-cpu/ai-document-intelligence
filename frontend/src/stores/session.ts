import { defineStore } from 'pinia'

import { api } from '@/api/client'
import type { SessionState } from '@/api/types'

export const useSessionStore = defineStore('session', {
  state: () => ({
    loaded: false,
    required: false,
    authenticated: true,
    reviewer: '',
  }),

  actions: {
    apply(state: SessionState) {
      this.required = state.required
      this.authenticated = state.authenticated
      this.reviewer = state.reviewer
    },

    async load(force = false) {
      if (this.loaded && !force) return
      this.apply(await api.getSession())
      this.loaded = true
    },

    async login(token: string) {
      this.apply(await api.login(token))
      this.loaded = true
    },

    async logout() {
      this.apply(await api.logout())
      this.loaded = true
    },
  },
})
