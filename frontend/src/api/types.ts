/** Shape of a successful GET /api/v1/health response. */
export type HealthResponse = {
  status: 'ok'
  database: 'ok'
  version: string
}

/** Error envelope used by every API error response (SPEC section 11). */
export type ApiErrorBody = {
  error: {
    code: string
    message: string
  }
}
