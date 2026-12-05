import type { ApiErrorBody } from './types'

const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? '/api/v1'

const INVALID_BODY = Symbol('invalid-json-body')

const NETWORK_ERROR_MESSAGE = 'Cannot reach the backend.'
const INVALID_RESPONSE_MESSAGE = 'The server returned an unexpected response.'

/** Error thrown for any failed API request. */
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

/** True when a request was cancelled on purpose instead of failing. */
export function isAbortError(error: unknown): boolean {
  return (
    typeof error === 'object' && error !== null && 'name' in error && error.name === 'AbortError'
  )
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
    return INVALID_BODY
  }
}

/** Perform a typed JSON request against the backend API. */
export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json')
  }
  if (typeof init?.body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { ...(init ?? {}), headers })
  } catch (error) {
    if (isAbortError(error)) {
      throw error
    }
    // The browser hides CORS/connection details; the API is local, so this is the
    // most useful safe message we can produce client-side.
    throw new ApiError(NETWORK_ERROR_MESSAGE, 'NETWORK_ERROR', 0)
  }

  const body = await readJson(response)

  if (!response.ok) {
    const error = isErrorBody(body) ? body.error : null
    throw new ApiError(
      error?.message ?? `Request failed (HTTP ${response.status}).`,
      error?.code ?? 'INTERNAL_ERROR',
      response.status,
    )
  }

  if (body === INVALID_BODY) {
    throw new ApiError(INVALID_RESPONSE_MESSAGE, 'INTERNAL_ERROR', response.status)
  }

  return body as T
}
