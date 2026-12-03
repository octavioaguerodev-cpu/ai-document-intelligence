interface ApiErrorBody {
  detail?: unknown
}

interface AxiosLikeError {
  response?: {
    status?: number
    data?: ApiErrorBody | unknown
  }
}

function firstMessage(value: unknown): string | null {
  if (typeof value === 'string') return value
  if (Array.isArray(value)) {
    const messages = value
      .map((item) => (item && typeof item === 'object' ? (item as { msg?: string }).msg : null))
      .filter((item): item is string => Boolean(item))
    return messages.length ? messages.join('; ') : null
  }
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>
    if (typeof record.message === 'string') return record.message
    if (typeof record.code === 'string') {
      return record.message ? `${record.code}: ${String(record.message)}` : record.code
    }
  }
  return null
}

/** Turn FastAPI's inconsistent error payloads into one readable message. */
export function errorMessage(error: unknown): string {
  const candidate = error as AxiosLikeError
  const data = candidate?.response?.data
  if (data && typeof data === 'object' && 'detail' in data) {
    const message = firstMessage((data as ApiErrorBody).detail)
    if (message) return message
  }
  if (typeof data === 'string' && data.trim()) return data
  const status = candidate?.response?.status
  if (status === 401) return 'Sesión expirada o no autorizada.'
  if (status === 413) return 'El archivo supera el límite permitido.'
  if (status === 429) return 'Demasiados intentos. Esperá unos segundos.'
  if (status) return `La operación falló (HTTP ${status}).`
  return 'No se pudo conectar con el servidor.'
}
