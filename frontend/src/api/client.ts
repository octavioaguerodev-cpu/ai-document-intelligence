import axios from 'axios'

import type {
  DocumentDetail,
  DocumentList,
  MetricsResponse,
  SessionState,
  UploadResponse,
} from './types'

export const http = axios.create({
  baseURL: '/api',
  withCredentials: true,
  timeout: 90_000,
})

http.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error?.response?.status === 401) {
      window.dispatchEvent(new Event('di:unauthorized'))
    }
    return Promise.reject(error)
  },
)

export interface DocumentQuery {
  status?: string
  limit?: number
  offset?: number
}

export interface ApprovalPayload {
  data?: Record<string, unknown>
  force?: boolean
  force_reason?: string
  notes?: string
}

export const api = {
  async getSession(): Promise<SessionState> {
    return (await http.get<SessionState>('/auth/session')).data
  },

  async login(token: string): Promise<SessionState> {
    return (await http.post<SessionState>('/auth/session', { token })).data
  },

  async logout(): Promise<SessionState> {
    return (await http.delete<SessionState>('/auth/session')).data
  },

  async listDocuments(params: DocumentQuery = {}): Promise<DocumentList> {
    return (await http.get<DocumentList>('/documents', { params })).data
  },

  async getDocument(id: string): Promise<DocumentDetail> {
    return (await http.get<DocumentDetail>(`/documents/${id}`)).data
  },

  async uploadDocument(file: File, onProgress?: (percent: number) => void): Promise<UploadResponse> {
    const form = new FormData()
    form.append('file', file)
    const response = await http.post<UploadResponse>('/documents', form, {
      onUploadProgress: (event) => {
        if (onProgress && event.total) {
          onProgress(Math.round((event.loaded / event.total) * 100))
        }
      },
    })
    return response.data
  },

  async retryDocument(id: string): Promise<{ id: string; accepted: boolean }> {
    return (await http.post<{ id: string; accepted: boolean }>(`/documents/${id}/retry`)).data
  },

  async saveCorrections(
    id: string,
    data: Record<string, unknown>,
    notes?: string,
  ): Promise<DocumentDetail> {
    return (await http.put<DocumentDetail>(`/documents/${id}/review`, { data, notes })).data
  },

  async approve(id: string, payload: ApprovalPayload): Promise<DocumentDetail> {
    return (await http.post<DocumentDetail>(`/documents/${id}/approve`, payload)).data
  },

  async reject(id: string, reason: string): Promise<DocumentDetail> {
    return (await http.post<DocumentDetail>(`/documents/${id}/reject`, { reason })).data
  },

  async getMetrics(): Promise<MetricsResponse> {
    return (await http.get<MetricsResponse>('/metrics')).data
  },

  async health(): Promise<{ status: string; provider: string }> {
    return (await axios.get<{ status: string; provider: string }>('/healthz')).data
  },
}
