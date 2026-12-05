import { useCallback, useEffect, useRef, useState } from 'react'

import { isAbortError } from '../api/client'
import { describeApiError } from '../api/errors'
import { fetchTechnologySources } from '../api/technologies'
import type { Source, SourceStatus } from '../api/types'

/** Poll interval while at least one source is queued or indexing. */
export const SOURCES_POLL_INTERVAL_MS = 2000

export type SourcesState =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; sources: Source[]; refreshError: string | null }

export type SourcesController = {
  state: SourcesState
  reload: (options?: { background?: boolean }) => Promise<void>
}

function isIndexing(status: SourceStatus): boolean {
  return status === 'pending' || status === 'processing'
}

/**
 * Load sources of one technology and poll while indexing is in progress. Polling
 * stops when every source reaches `ready`/`failed`, when the technology changes or
 * when the component unmounts.
 */
export function useSources(technologyId: string | null): SourcesController {
  const [state, setState] = useState<SourcesState>({ kind: 'idle' })
  const controllerRef = useRef<AbortController | null>(null)
  const technologyIdRef = useRef(technologyId)

  useEffect(() => {
    technologyIdRef.current = technologyId
  }, [technologyId])

  const reload = useCallback(
    async (options?: { background?: boolean }): Promise<void> => {
      const requestedTechnologyId = technologyId
      if (!requestedTechnologyId || technologyIdRef.current !== requestedTechnologyId) {
        return
      }

      controllerRef.current?.abort()
      const controller = new AbortController()
      controllerRef.current = controller

      if (!options?.background) {
        setState({ kind: 'loading' })
      }

      try {
        const sources = await fetchTechnologySources(requestedTechnologyId, controller.signal)
        if (!controller.signal.aborted && technologyIdRef.current === requestedTechnologyId) {
          setState({ kind: 'ready', sources, refreshError: null })
        }
      } catch (error) {
        if (
          controller.signal.aborted ||
          technologyIdRef.current !== requestedTechnologyId ||
          isAbortError(error)
        ) {
          return
        }
        const message = describeApiError(error)
        setState((previous) =>
          previous.kind === 'ready'
            ? { ...previous, refreshError: message }
            : { kind: 'error', message },
        )
      }
    },
    [technologyId],
  )

  useEffect(() => {
    if (!technologyId) {
      setState({ kind: 'idle' })
      return
    }
    setState({ kind: 'loading' })
    void reload()

    return () => {
      controllerRef.current?.abort()
    }
  }, [technologyId, reload])

  useEffect(() => {
    if (state.kind !== 'ready' || !state.sources.some((source) => isIndexing(source.status))) {
      return
    }
    const timer = setTimeout(() => {
      void reload({ background: true })
    }, SOURCES_POLL_INTERVAL_MS)

    return () => {
      clearTimeout(timer)
    }
  }, [reload, state])

  return { state, reload }
}
