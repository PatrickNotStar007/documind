import { apiRequest } from './client'
import type { ReindexResponse, Source, Technology } from './types'

/** GET /api/v1/technologies — the preset and user-defined catalog (FR-01). */
export function fetchTechnologies(signal?: AbortSignal): Promise<Technology[]> {
  return apiRequest<Technology[]>('/technologies', { signal })
}

/** GET /api/v1/technologies/{id}/sources — sources and their indexing status. */
export function fetchTechnologySources(
  technologyId: string,
  signal?: AbortSignal,
): Promise<Source[]> {
  return apiRequest<Source[]>(`/technologies/${technologyId}/sources`, { signal })
}

/** POST /api/v1/technologies/{id}/sources/url — add a web source (FR-02). */
export function addUrlSource(technologyId: string, url: string): Promise<Source> {
  return apiRequest<Source>(`/technologies/${technologyId}/sources/url`, {
    method: 'POST',
    body: JSON.stringify({ url }),
  })
}

/** POST /api/v1/technologies/{id}/sources/upload — upload a PDF or Markdown file. */
export function uploadSource(technologyId: string, file: File): Promise<Source> {
  const body = new FormData()
  body.append('file', file)
  return apiRequest<Source>(`/technologies/${technologyId}/sources/upload`, {
    method: 'POST',
    body,
  })
}

/** POST /api/v1/sources/{id}/reindex — manual re-index (FR-05). */
export function reindexSource(sourceId: string): Promise<ReindexResponse> {
  return apiRequest<ReindexResponse>(`/sources/${sourceId}/reindex`, { method: 'POST' })
}
