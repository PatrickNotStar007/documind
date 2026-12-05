import { vi } from 'vitest'

import type {
  AnswerResponse,
  AnswerSource,
  ReindexResponse,
  Source,
  Technology,
} from '../api/types'

export const TECHNOLOGY_A: Technology = {
  id: '11111111-1111-4111-8111-111111111111',
  name: 'Example Technology',
  slug: 'example-technology',
  description: 'A technology used in UI tests.',
  created_at: '2026-01-01T09:00:00Z',
}

export const TECHNOLOGY_B: Technology = {
  id: '22222222-2222-4222-8222-222222222222',
  name: 'Another Technology',
  slug: 'another-technology',
  description: null,
  created_at: '2026-01-02T09:00:00Z',
}

export const SOURCE_ID = '33333333-3333-4333-8333-333333333333'
export const CHUNK_ID = '44444444-4444-4444-8444-444444444444'
export const VERSION_ID = '55555555-5555-4555-8555-555555555555'

export function makeSource(overrides: Partial<Source> = {}): Source {
  return {
    id: SOURCE_ID,
    technology_id: TECHNOLOGY_A.id,
    source_type: 'web',
    title: 'Getting started',
    source_url: 'https://docs.example.com/start',
    file_name: null,
    status: 'ready',
    last_indexed_at: '2026-01-03T10:00:00Z',
    active_index_version_id: VERSION_ID,
    created_at: '2026-01-01T09:00:00Z',
    updated_at: '2026-01-03T10:00:00Z',
    ...overrides,
  }
}

export function makeAnswerSource(overrides: Partial<AnswerSource> = {}): AnswerSource {
  return {
    source_id: SOURCE_ID,
    chunk_id: CHUNK_ID,
    title: 'Getting started',
    url: 'https://docs.example.com/start',
    page: 3,
    quote: 'Run the installer from the project root.',
    ...overrides,
  }
}

export function makeAnswer(overrides: Partial<AnswerResponse> = {}): AnswerResponse {
  return {
    answer: 'Run the installer and open the guide.',
    insufficient_context: false,
    limitations: [],
    sources: [makeAnswerSource()],
    ...overrides,
  }
}

export function makeReindexResponse(overrides: Partial<ReindexResponse> = {}): ReindexResponse {
  return {
    source_id: SOURCE_ID,
    index_version_id: VERSION_ID,
    version_status: 'staging',
    source_status: 'processing',
    ...overrides,
  }
}

export function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response
}

export function apiErrorResponse(
  code: string,
  status: number,
  message = 'Safe server message.',
): Response {
  return jsonResponse({ error: { code, message } }, status)
}

export function requestUrl(input: RequestInfo | URL): string {
  if (typeof input === 'string') {
    return input
  }
  if (input instanceof URL) {
    return input.toString()
  }
  return input.url
}

export type ApiHandler = (
  url: string,
  init: RequestInit | undefined,
) => Response | Promise<Response>

/** Stub global fetch with a URL-aware handler and return the mock for assertions. */
export function stubFetch(handler: ApiHandler) {
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
    handler(requestUrl(input), init),
  )
  vi.stubGlobal('fetch', mock)
  return mock
}
