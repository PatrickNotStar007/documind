import { useCallback, useEffect, useState } from 'react'
import type { ReactElement } from 'react'

import { ApiError } from './api/client'
import { fetchHealth } from './api/health'
import type { HealthResponse } from './api/types'

type HealthState =
  { kind: 'loading' } | { kind: 'ok'; health: HealthResponse } | { kind: 'error'; message: string }

const INITIAL_STATE: HealthState = { kind: 'loading' }

export default function App(): ReactElement {
  const [state, setState] = useState<HealthState>(INITIAL_STATE)
  const [reloadToken, setReloadToken] = useState(0)

  const retry = useCallback(() => {
    setState({ kind: 'loading' })
    setReloadToken((token) => token + 1)
  }, [])

  useEffect(() => {
    const controller = new AbortController()

    const load = async (): Promise<void> => {
      try {
        const health = await fetchHealth(controller.signal)
        if (!controller.signal.aborted) {
          setState({ kind: 'ok', health })
        }
      } catch (error) {
        if (controller.signal.aborted) {
          return
        }
        const message = error instanceof ApiError ? error.message : 'Backend is unreachable.'
        setState({ kind: 'error', message })
      }
    }

    void load()

    return () => {
      controller.abort()
    }
  }, [reloadToken])

  return (
    <main className="app">
      <header className="app__header">
        <h1>DocuMind</h1>
        <p className="app__subtitle">Answers grounded in the selected documentation.</p>
      </header>

      <section className="card" aria-live="polite">
        <h2>Backend status</h2>
        {state.kind === 'loading' && <p className="status status--loading">Checking backend…</p>}
        {state.kind === 'ok' && (
          <p className="status status--ok">
            Connected to API {state.health.version} — database is {state.health.database}.
          </p>
        )}
        {state.kind === 'error' && (
          <div className="status status--error" role="alert">
            <p>{state.message}</p>
            <button type="button" onClick={retry}>
              Retry
            </button>
          </div>
        )}
      </section>

      <p className="app__note">
        Chat, technology catalog and source management arrive in later phases.
      </p>
    </main>
  )
}
