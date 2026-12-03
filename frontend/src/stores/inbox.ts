import { defineStore } from 'pinia'

import { api } from '@/api/client'
import { errorMessage } from '@/api/errors'
import type { DocumentSummary } from '@/api/types'

export const useInboxStore = defineStore('inbox', {
  state: () => ({
    items: [] as DocumentSummary[],
    total: 0,
    status: '',
    page: 1,
    rowsPerPage: 20,
    loading: false,
    error: '',
    counts: {} as Record<string, number>,
  }),

  getters: {
    offset(state): number {
      return (state.page - 1) * state.rowsPerPage
    },
    countsTotal(state): number {
      return Object.values(state.counts).reduce((sum, value) => sum + value, 0)
    },
  },

  actions: {
    async fetch() {
      this.loading = true
      this.error = ''
      try {
        const data = await api.listDocuments({
          status: this.status || undefined,
          limit: this.rowsPerPage,
          offset: this.offset,
        })
        this.items = data.items
        this.total = data.total
      } catch (error) {
        this.error = errorMessage(error)
        this.items = []
        this.total = 0
      } finally {
        this.loading = false
      }
    },

    async fetchCounts() {
      try {
        const metrics = await api.getMetrics()
        this.counts = metrics.operational.documents_by_status
      } catch {
        // The counters are decorative; a failure must not break the inbox.
      }
    },

    async setStatus(status: string) {
      this.status = status
      this.page = 1
      await this.fetch()
    },

    async setPage(page: number, rowsPerPage: number) {
      this.page = page
      this.rowsPerPage = rowsPerPage
      await this.fetch()
    },

    async reload() {
      await Promise.all([this.fetch(), this.fetchCounts()])
    },
  },
})
