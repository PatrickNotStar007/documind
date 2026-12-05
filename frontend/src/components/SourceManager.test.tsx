import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { SourceManager } from './SourceManager'
import type { SourcesState } from '../hooks/useSources'
import {
  SOURCE_ID,
  TECHNOLOGY_A,
  apiErrorResponse,
  jsonResponse,
  makeReindexResponse,
  makeSource,
  stubFetch,
} from '../test/api'

const READY_STATE: SourcesState = { kind: 'ready', sources: [], refreshError: null }

function renderManager(state: SourcesState = READY_STATE, onReload = vi.fn()) {
  render(<SourceManager technologyId={TECHNOLOGY_A.id} state={state} onReload={onReload} />)
  return { onReload }
}

describe('SourceManager', () => {
  it('shows every source status and a message for a failed source', () => {
    renderManager({
      kind: 'ready',
      refreshError: null,
      sources: [
        makeSource({ id: 'a', status: 'pending' }),
        makeSource({ id: 'b', status: 'processing' }),
        makeSource({ id: 'c', status: 'ready' }),
        makeSource({ id: 'd', status: 'failed' }),
      ],
    })

    expect(screen.getByText('Queued')).toBeInTheDocument()
    expect(screen.getByText('Indexing')).toBeInTheDocument()
    expect(screen.getByText('Indexed')).toBeInTheDocument()
    expect(screen.getByText('Failed')).toBeInTheDocument()
    expect(screen.getByText(/indexing failed\. run re-index/i)).toBeInTheDocument()

    const buttons = screen.getAllByRole('button', { name: 'Re-index' })
    expect(buttons[0]).toBeDisabled()
    expect(buttons[1]).toBeDisabled()
    expect(buttons[2]).toBeEnabled()
    expect(buttons[3]).toBeEnabled()
  })

  it('shows an empty state when the technology has no sources', () => {
    renderManager()

    expect(screen.getByText(/no sources for this technology yet/i)).toBeInTheDocument()
  })

  it('shows a safe error when the source list cannot load and retries', () => {
    const { onReload } = renderManager({
      kind: 'error',
      message: 'The database is unavailable. Try again later.',
    })

    expect(screen.getByRole('alert')).toHaveTextContent(/database is unavailable/i)
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(onReload).toHaveBeenCalledTimes(1)
  })

  it('adds a documentation URL and reloads the list', async () => {
    const fetchMock = stubFetch(() => jsonResponse(makeSource()))
    const { onReload } = renderManager()

    const input = screen.getByLabelText('Documentation URL')
    fireEvent.change(input, { target: { value: 'https://docs.example.com/guide' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add URL' }))

    expect(await screen.findByText(/source added/i)).toBeInTheDocument()
    expect(onReload).toHaveBeenCalledTimes(1)

    const [calledUrl, init] = fetchMock.mock.calls[0]!
    expect(calledUrl).toContain(`/technologies/${TECHNOLOGY_A.id}/sources/url`)
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({
      url: 'https://docs.example.com/guide',
    })
  })

  it('rejects an invalid URL on the client without calling the API', () => {
    const fetchMock = stubFetch(() => jsonResponse(makeSource()))
    renderManager()

    fireEvent.change(screen.getByLabelText('Documentation URL'), {
      target: { value: 'not-a-url' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add URL' }))

    expect(screen.getByRole('alert')).toHaveTextContent(/full http\(s\) documentation url/i)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('shows a safe server message when adding a URL fails', async () => {
    stubFetch(() => apiErrorResponse('URL_NOT_ALLOWED', 400, 'Internal details must not leak.'))
    renderManager()

    fireEvent.change(screen.getByLabelText('Documentation URL'), {
      target: { value: 'https://private.example.com/' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add URL' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/public http\(s\) documentation url/i)
    expect(alert).not.toHaveTextContent(/internal details/i)
  })

  it('rejects an unsupported file type on the client', () => {
    const fetchMock = stubFetch(() => jsonResponse(makeSource()))
    renderManager()

    const file = new File(['notes'], 'notes.txt', { type: 'text/plain' })
    fireEvent.change(screen.getByLabelText('PDF or Markdown file'), {
      target: { files: [file] },
    })

    expect(screen.getByRole('alert')).toHaveTextContent(/choose a pdf/i)
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('rejects a file that exceeds the client-side size limit', () => {
    const fetchMock = stubFetch(() => jsonResponse(makeSource()))
    renderManager()

    const file = new File(['x'], 'guide.md', { type: 'text/markdown' })
    Object.defineProperty(file, 'size', { value: 2 * 1024 * 1024 + 1 })
    fireEvent.change(screen.getByLabelText('PDF or Markdown file'), {
      target: { files: [file] },
    })

    expect(screen.getByRole('alert')).toHaveTextContent(/markdown files must be 2 mb or smaller/i)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('uploads a valid file as multipart form data', async () => {
    const fetchMock = stubFetch(() => jsonResponse(makeSource()))
    const { onReload } = renderManager()

    const file = new File(['# Guide'], 'guide.md', { type: 'text/markdown' })
    fireEvent.change(screen.getByLabelText('PDF or Markdown file'), {
      target: { files: [file] },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }))

    expect(await screen.findByText(/file uploaded/i)).toBeInTheDocument()
    expect(onReload).toHaveBeenCalledTimes(1)

    const [calledUrl, init] = fetchMock.mock.calls[0]!
    expect(calledUrl).toContain(`/technologies/${TECHNOLOGY_A.id}/sources/upload`)
    expect(init?.method).toBe('POST')
    expect(init?.body).toBeInstanceOf(FormData)
    expect((init?.body as FormData).get('file')).toBe(file)
  })

  it('starts a manual re-index and reloads the list', async () => {
    const fetchMock = stubFetch(() => jsonResponse(makeReindexResponse()))
    const { onReload } = renderManager({
      kind: 'ready',
      refreshError: null,
      sources: [makeSource()],
    })

    fireEvent.click(screen.getByRole('button', { name: 'Re-index' }))

    expect(await screen.findByText(/re-index started/i)).toBeInTheDocument()
    expect(onReload).toHaveBeenCalledTimes(1)

    const [calledUrl, init] = fetchMock.mock.calls[0]!
    expect(calledUrl).toContain(`/sources/${SOURCE_ID}/reindex`)
    expect(init?.method).toBe('POST')
  })

  it('keeps the list visible when a background refresh fails', () => {
    renderManager({
      kind: 'ready',
      sources: [makeSource()],
      refreshError: 'Cannot reach the backend. Check that it is running and try again.',
    })

    expect(screen.getByText('Getting started')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(/cannot reach the backend/i)
  })
})
