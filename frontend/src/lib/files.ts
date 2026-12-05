/**
 * Client-side upload checks. They mirror the default backend limits
 * (UPLOAD_MAX_PDF_BYTES / UPLOAD_MAX_MARKDOWN_BYTES) so obvious mistakes fail
 * before the upload; the server limit always remains authoritative.
 */
export const MAX_PDF_BYTES = 20 * 1024 * 1024
export const MAX_MARKDOWN_BYTES = 2 * 1024 * 1024

const PDF_EXTENSIONS = ['.pdf']
const MARKDOWN_EXTENSIONS = ['.md', '.markdown']

function fileName(file: File): string {
  return file.name.toLowerCase()
}

/** Return a safe, user-facing validation message, or null when the file is acceptable. */
export function validateUploadFile(file: File): string | null {
  const name = fileName(file)
  const isPdf = PDF_EXTENSIONS.some((extension) => name.endsWith(extension))
  const isMarkdown = MARKDOWN_EXTENSIONS.some((extension) => name.endsWith(extension))

  if (!isPdf && !isMarkdown) {
    return 'Choose a PDF (.pdf) or Markdown (.md, .markdown) file.'
  }
  if (file.size === 0) {
    return 'This file is empty.'
  }
  if (isPdf && file.size > MAX_PDF_BYTES) {
    return 'PDF files must be 20 MB or smaller.'
  }
  if (isMarkdown && file.size > MAX_MARKDOWN_BYTES) {
    return 'Markdown files must be 2 MB or smaller.'
  }
  return null
}
