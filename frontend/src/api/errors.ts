import { ApiError } from './client'

/**
 * Safe, user-facing messages keyed by the stable API error codes (SPEC section 11).
 * The backend message is not echoed: codes are stable, free text is not.
 */
const MESSAGES: Record<string, string> = {
  INVALID_INPUT: 'The request is invalid. Check the entered values and try again.',
  UNSUPPORTED_FILE_TYPE: 'Only PDF and Markdown files are supported.',
  FILE_TOO_LARGE: 'The file is larger than the allowed limit.',
  URL_NOT_ALLOWED: 'This URL cannot be used. Add a public http(s) documentation URL.',
  SOURCE_FETCH_FAILED: 'The documentation page could not be downloaded.',
  DOCUMENT_PARSE_FAILED: 'The document could not be read.',
  INDEXING_FAILED: 'Indexing failed. Try re-indexing the source.',
  NO_INDEXED_DOCUMENTS: 'No indexed documentation is available for this technology yet.',
  INSUFFICIENT_CONTEXT: 'The selected documentation does not contain enough information.',
  LLM_PROVIDER_ERROR: 'The language model is unavailable right now. Try again.',
  EMBEDDING_PROVIDER_ERROR: 'The search index is unavailable right now. Try again.',
  DATABASE_ERROR: 'The database is unavailable. Try again later.',
  INTERNAL_ERROR: 'Something went wrong. Try again.',
  NETWORK_ERROR: 'Cannot reach the backend. Check that it is running and try again.',
}

const FALLBACK_MESSAGE = 'Something went wrong. Try again.'

const RATE_LIMITED_MESSAGE = 'Too many requests. Wait a moment and try again.'

/** Turn any request failure into a safe message without technical details. */
export function describeApiError(error: unknown): string {
  if (error instanceof ApiError) {
    // Rate limiting reuses the stable INVALID_INPUT catalogue code, so the status is
    // the only signal that distinguishes it from a genuinely invalid request.
    if (error.status === 429) {
      return RATE_LIMITED_MESSAGE
    }
    return MESSAGES[error.code] ?? FALLBACK_MESSAGE
  }
  return MESSAGES.NETWORK_ERROR ?? FALLBACK_MESSAGE
}
