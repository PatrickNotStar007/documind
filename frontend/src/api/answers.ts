import { apiRequest } from './client'
import type { AnswerRequest, AnswerResponse } from './types'

/** POST /api/v1/answers — one independent grounded question (FR-06..FR-09). */
export function askQuestion(
  technologyId: string,
  question: string,
  signal?: AbortSignal,
): Promise<AnswerResponse> {
  const body: AnswerRequest = { technology_id: technologyId, question }
  return apiRequest<AnswerResponse>('/answers', {
    method: 'POST',
    body: JSON.stringify(body),
    signal,
  })
}
