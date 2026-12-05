import { describe, expect, it } from 'vitest'

import { normalizeDocumentationUrl, safeHttpUrl } from './url'

describe('safeHttpUrl', () => {
  it('accepts absolute http(s) URLs', () => {
    expect(safeHttpUrl('https://docs.example.com/guide')).toBe('https://docs.example.com/guide')
    expect(safeHttpUrl('http://docs.example.com')).toBe('http://docs.example.com/')
  })

  it('rejects non-http schemes, credentials, relative URLs and empty values', () => {
    expect(safeHttpUrl('javascript:alert(1)')).toBeNull()
    expect(safeHttpUrl('data:text/html,hello')).toBeNull()
    expect(safeHttpUrl('ftp://docs.example.com')).toBeNull()
    expect(safeHttpUrl('https://user:secret@docs.example.com/guide')).toBeNull()
    expect(safeHttpUrl('/guide')).toBeNull()
    expect(safeHttpUrl('')).toBeNull()
    expect(safeHttpUrl(null)).toBeNull()
  })

  it('normalises a submitted documentation URL', () => {
    expect(normalizeDocumentationUrl('  https://docs.example.com/guide  ')).toBe(
      'https://docs.example.com/guide',
    )
    expect(normalizeDocumentationUrl('not-a-url')).toBeNull()
  })
})
