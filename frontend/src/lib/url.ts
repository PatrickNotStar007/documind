/**
 * Accept only absolute http(s) URLs for display or submission. Everything else
 * (including `javascript:` and relative URLs) is rejected. The backend performs
 * the authoritative SSRF check; this is a UI guard and a safe-rendering guard.
 */
export function safeHttpUrl(value: string | null | undefined): string | null {
  if (!value) {
    return null
  }
  try {
    const url = new URL(value)
    if (url.protocol !== 'http:' && url.protocol !== 'https:') {
      return null
    }
    if (!url.hostname || url.username || url.password) {
      return null
    }
    return url.toString()
  } catch {
    return null
  }
}

/** Normalise a URL typed into the add-source form, or return null when invalid. */
export function normalizeDocumentationUrl(value: string): string | null {
  return safeHttpUrl(value.trim())
}
