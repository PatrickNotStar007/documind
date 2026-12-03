import type { ApiErrorBody } from './types'

const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? '/api/v1'

/** Error thrown for any non-2xx API response. */
export class ApiError extends Error {
  readonly code: string
  readonly status: number

  constructor(message: string, code: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
  }
}

function isErrorBody(value: unknown): value is ApiErrorBody {
  if (typeof value !== 'object' || value === null) {
    return false
  }
  const error = (value as { error?: unknown }).error
  if (typeof error !== 'object' || error === null) {
    return false
  }
  const { code, message } = error as { code?: unknown; message?: unknown }
  return typeof code === 'string' && typeof message === 'string'
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json()
  } catch {
    return null
  }
}

/** Perform a typed JSON request against the backend API. */
export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json')
  }

  const response = await fetch(`${API_BASE_URL}${path}`, { ...(init ?? {}), headers })

  if (!response.ok) {
    const body = await readJson(response)
    const error = isErrorBody(body) ? body.error : null
    throw new ApiError(
      error?.message ?? `Request failed (HTTP ${response.status}).`,
      error?.code ?? 'INTERNAL_ERROR',
      response.status,
    )
  }

  return (await response.json()) as T
}
