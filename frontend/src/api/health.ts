import { apiRequest } from './client'
import type { HealthResponse } from './types'

/** GET /api/v1/health — application and database status. */
export function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest<HealthResponse>('/health', { signal })
}
