import { useCallback, useEffect, useState } from 'react'

import { isAbortError } from '../api/client'
import { describeApiError } from '../api/errors'
import { fetchTechnologies } from '../api/technologies'
import type { Technology } from '../api/types'

export type CatalogState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; technologies: Technology[] }

/** Load the technology catalog and expose an explicit retry. */
export function useCatalog(): { state: CatalogState; reload: () => void } {
  const [state, setState] = useState<CatalogState>({ kind: 'loading' })
  const [reloadToken, setReloadToken] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setState({ kind: 'loading' })

    const load = async (): Promise<void> => {
      try {
        const technologies = await fetchTechnologies(controller.signal)
        if (!controller.signal.aborted) {
          setState({ kind: 'ready', technologies })
        }
      } catch (error) {
        if (controller.signal.aborted || isAbortError(error)) {
          return
        }
        setState({ kind: 'error', message: describeApiError(error) })
      }
    }

    void load()

    return () => {
      controller.abort()
    }
  }, [reloadToken])

  const reload = useCallback(() => {
    setReloadToken((token) => token + 1)
  }, [])

  return { state, reload }
}
