import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from './App'

const HEALTH_PAYLOAD = { status: 'ok', database: 'ok', version: '0.1.0' }

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response
}

describe('App', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('shows the backend health status', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(HEALTH_PAYLOAD)))

    render(<App />)

    expect(await screen.findByText(/connected to api/i)).toBeInTheDocument()
  })

  it('shows a safe error message when the backend is unreachable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))

    render(<App />)

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/unreachable/i)
  })
})
