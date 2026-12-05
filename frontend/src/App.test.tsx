import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import App from './App'
import {
  TECHNOLOGY_A,
  TECHNOLOGY_B,
  apiErrorResponse,
  jsonResponse,
  makeAnswer,
  makeSource,
  stubFetch,
} from './test/api'

describe('App', () => {
  it('shows the catalog and the initial chat state', async () => {
    stubFetch(() => jsonResponse([TECHNOLOGY_A]))
    localStorage.clear()

    render(<App />)

    const select = await screen.findByRole('combobox', { name: 'Technology' })
    expect(select).toHaveValue('')
    expect(screen.getByLabelText('Question')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
    expect(screen.getByText(/select a technology to manage/i)).toBeInTheDocument()
    expect(localStorage.length).toBe(0)
  })

  it('shows the catalog loading state', async () => {
    let resolveCatalog: (response: Response) => void = () => undefined
    const pending = new Promise<Response>((resolve) => {
      resolveCatalog = resolve
    })
    stubFetch(() => pending)

    render(<App />)

    expect(screen.getByText(/loading technologies/i)).toBeInTheDocument()
    await act(async () => {
      resolveCatalog(jsonResponse([TECHNOLOGY_A]))
    })
    expect(await screen.findByRole('combobox', { name: 'Technology' })).toBeInTheDocument()
  })

  it('shows an empty catalog with a refresh action', async () => {
    stubFetch(() => jsonResponse([]))

    render(<App />)

    expect(await screen.findByText(/no technologies are available yet/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeInTheDocument()
  })

  it('shows a safe catalog error and retries', async () => {
    let calls = 0
    stubFetch(() => {
      calls += 1
      if (calls === 1) {
        return apiErrorResponse('DATABASE_ERROR', 503, 'Driver details must not leak.')
      }
      return jsonResponse([TECHNOLOGY_A])
    })

    render(<App />)

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/database is unavailable/i)
    expect(alert).not.toHaveTextContent(/driver details/i)

    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('combobox', { name: 'Technology' })).toBeInTheDocument()
  })

  it('loads only the selected technology sources', async () => {
    const fetchMock = stubFetch((url) => {
      if (url.endsWith('/technologies')) {
        return jsonResponse([TECHNOLOGY_A])
      }
      if (url.includes('/sources')) {
        return jsonResponse([makeSource()])
      }
      return apiErrorResponse('INTERNAL_ERROR', 500)
    })

    render(<App />)

    fireEvent.change(await screen.findByRole('combobox', { name: 'Technology' }), {
      target: { value: TECHNOLOGY_A.id },
    })

    expect(await screen.findByText('Getting started')).toBeInTheDocument()
    expect(screen.getByText('Indexed')).toBeInTheDocument()
    expect(screen.getByLabelText('Question')).toBeEnabled()

    const sourceCall = fetchMock.mock.calls.find(([url]) => String(url).includes('/sources'))
    expect(sourceCall).toBeDefined()
    expect(String(sourceCall?.[0])).toContain(`/technologies/${TECHNOLOGY_A.id}/sources`)
  })

  it('ignores a late source action from the previously selected technology', async () => {
    let resolveAdd: (response: Response) => void = () => undefined
    const pendingAdd = new Promise<Response>((resolve) => {
      resolveAdd = resolve
    })
    const fetchMock = stubFetch((url, init) => {
      const method = (init?.method ?? 'GET').toUpperCase()
      if (url.endsWith('/technologies')) {
        return jsonResponse([TECHNOLOGY_A, TECHNOLOGY_B])
      }
      if (method === 'POST' && url.endsWith('/sources/url')) {
        return pendingAdd
      }
      if (url.endsWith(`/technologies/${TECHNOLOGY_A.id}/sources`)) {
        return jsonResponse([makeSource({ title: 'A documentation' })])
      }
      if (url.endsWith(`/technologies/${TECHNOLOGY_B.id}/sources`)) {
        return jsonResponse([
          makeSource({
            id: 'source-b',
            technology_id: TECHNOLOGY_B.id,
            title: 'B documentation',
          }),
        ])
      }
      return apiErrorResponse('INTERNAL_ERROR', 500)
    })

    render(<App />)
    const select = await screen.findByRole('combobox', { name: 'Technology' })
    fireEvent.change(select, { target: { value: TECHNOLOGY_A.id } })
    expect(await screen.findByText('A documentation')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Documentation URL'), {
      target: { value: 'https://docs.example.com/a' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add URL' }))

    fireEvent.change(select, { target: { value: TECHNOLOGY_B.id } })
    expect(await screen.findByText('B documentation')).toBeInTheDocument()
    expect(screen.queryByText('A documentation')).not.toBeInTheDocument()

    await act(async () => {
      resolveAdd(jsonResponse(makeSource()))
    })

    expect(screen.getByText('B documentation')).toBeInTheDocument()
    expect(screen.queryByText('A documentation')).not.toBeInTheDocument()

    const sourceRequestsForA = fetchMock.mock.calls.filter(
      ([url, init]) =>
        String(url).endsWith(`/technologies/${TECHNOLOGY_A.id}/sources`) &&
        (init?.method ?? 'GET').toUpperCase() === 'GET',
    )
    expect(sourceRequestsForA).toHaveLength(1)
  })

  it('runs the smoke flow: select technology, ask, see the answer and sources', async () => {
    let resolveAnswer: (response: Response) => void = () => undefined
    const pendingAnswer = new Promise<Response>((resolve) => {
      resolveAnswer = resolve
    })
    const fetchMock = stubFetch((url) => {
      if (url.endsWith('/technologies')) {
        return jsonResponse([TECHNOLOGY_A])
      }
      if (url.includes('/sources')) {
        return jsonResponse([makeSource()])
      }
      if (url.endsWith('/answers')) {
        return pendingAnswer
      }
      return apiErrorResponse('INTERNAL_ERROR', 500)
    })

    render(<App />)

    fireEvent.change(await screen.findByRole('combobox', { name: 'Technology' }), {
      target: { value: TECHNOLOGY_A.id },
    })

    fireEvent.change(screen.getByLabelText('Question'), {
      target: { value: 'How do I start?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))

    expect(await screen.findByText(/searching indexed documentation/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /searching/i })).toBeDisabled()

    await act(async () => {
      resolveAnswer(jsonResponse(makeAnswer()))
    })

    const heading = await screen.findByRole('heading', { name: 'Answer' })
    expect(heading).toHaveFocus()
    expect(screen.getByText('Run the installer and open the guide.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Getting started' })).toHaveAttribute(
      'href',
      'https://docs.example.com/start',
    )

    const answerCall = fetchMock.mock.calls.find(([url]) => String(url).endsWith('/answers'))
    expect(answerCall).toBeDefined()
    expect(JSON.parse(String(answerCall?.[1]?.body))).toEqual({
      technology_id: TECHNOLOGY_A.id,
      question: 'How do I start?',
    })
  })

  it('shows the no-indexed-documents state for a 409 answer response', async () => {
    stubFetch((url) => {
      if (url.endsWith('/technologies')) {
        return jsonResponse([TECHNOLOGY_A])
      }
      if (url.includes('/sources')) {
        return jsonResponse([makeSource()])
      }
      return apiErrorResponse('NO_INDEXED_DOCUMENTS', 409)
    })

    render(<App />)
    fireEvent.change(await screen.findByRole('combobox', { name: 'Technology' }), {
      target: { value: TECHNOLOGY_A.id },
    })
    fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'Anything?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))

    expect(
      await screen.findByRole('heading', { name: 'No indexed documentation' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/add a source in the sources panel/i)).toBeInTheDocument()
  })

  it('shows a safe answer error and retries the same question', async () => {
    let answerCalls = 0
    stubFetch((url) => {
      if (url.endsWith('/technologies')) {
        return jsonResponse([TECHNOLOGY_A])
      }
      if (url.includes('/sources')) {
        return jsonResponse([makeSource()])
      }
      answerCalls += 1
      if (answerCalls === 1) {
        return apiErrorResponse('LLM_PROVIDER_ERROR', 502, 'Provider payload must not leak.')
      }
      return jsonResponse(makeAnswer())
    })

    render(<App />)
    fireEvent.change(await screen.findByRole('combobox', { name: 'Technology' }), {
      target: { value: TECHNOLOGY_A.id },
    })
    fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'How do I start?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/language model is unavailable/i)
    expect(alert).not.toHaveTextContent(/provider payload/i)

    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { name: 'Answer' })).toBeInTheDocument()
    expect(answerCalls).toBe(2)
  })

  it('clears the in-memory answer when the page is remounted', async () => {
    stubFetch((url) => {
      if (url.endsWith('/technologies')) {
        return jsonResponse([TECHNOLOGY_A])
      }
      if (url.includes('/sources')) {
        return jsonResponse([makeSource()])
      }
      return jsonResponse(makeAnswer())
    })

    const first = render(<App />)
    fireEvent.change(await screen.findByRole('combobox', { name: 'Technology' }), {
      target: { value: TECHNOLOGY_A.id },
    })
    fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'How do I start?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    expect(await screen.findByRole('heading', { name: 'Answer' })).toBeInTheDocument()

    first.unmount()
    render(<App />)
    await screen.findByRole('combobox', { name: 'Technology' })

    expect(screen.queryByRole('heading', { name: 'Answer' })).not.toBeInTheDocument()
    expect(screen.queryByText('Run the installer and open the guide.')).not.toBeInTheDocument()
    expect(localStorage.length).toBe(0)
  })

  it('polls sources while indexing and stops showing an active status', async () => {
    let sourceCalls = 0
    stubFetch((url) => {
      if (url.endsWith('/technologies')) {
        return jsonResponse([TECHNOLOGY_A])
      }
      if (url.includes('/sources')) {
        sourceCalls += 1
        if (sourceCalls === 1) {
          return jsonResponse([
            makeSource({
              status: 'pending',
              active_index_version_id: null,
              last_indexed_at: null,
            }),
          ])
        }
        return jsonResponse([makeSource({ status: 'ready' })])
      }
      return apiErrorResponse('INTERNAL_ERROR', 500)
    })

    render(<App />)
    fireEvent.change(await screen.findByRole('combobox', { name: 'Technology' }), {
      target: { value: TECHNOLOGY_A.id },
    })

    expect(await screen.findByText('Queued')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('Indexed')).toBeInTheDocument(), {
      timeout: 5000,
    })
    expect(sourceCalls).toBeGreaterThanOrEqual(2)
  })
})
