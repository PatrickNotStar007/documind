import { describe, expect, it } from 'vitest'

import { MAX_MARKDOWN_BYTES, MAX_PDF_BYTES, validateUploadFile } from './files'

function fileWithSize(name: string, size: number): File {
  const file = new File(['x'], name)
  Object.defineProperty(file, 'size', { value: size })
  return file
}

describe('validateUploadFile', () => {
  it('accepts PDF and Markdown files within the limits', () => {
    expect(validateUploadFile(new File(['%PDF-'], 'guide.pdf'))).toBeNull()
    expect(validateUploadFile(new File(['# Guide'], 'guide.md'))).toBeNull()
    expect(validateUploadFile(new File(['# Guide'], 'guide.markdown'))).toBeNull()
  })

  it('rejects unsupported extensions and empty files', () => {
    expect(validateUploadFile(new File(['notes'], 'notes.txt'))).toMatch(/choose a pdf/i)
    expect(validateUploadFile(new File([], 'empty.md'))).toMatch(/empty/i)
  })

  it('rejects files above the mirrored backend limits', () => {
    expect(validateUploadFile(fileWithSize('guide.pdf', MAX_PDF_BYTES + 1))).toMatch(
      /20 mb or smaller/i,
    )
    expect(validateUploadFile(fileWithSize('guide.md', MAX_MARKDOWN_BYTES + 1))).toMatch(
      /2 mb or smaller/i,
    )
  })
})
