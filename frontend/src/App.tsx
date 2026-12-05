import { useCallback, useEffect, useRef, useState } from 'react'

import { askQuestion } from './api/answers'
import { ApiError } from './api/client'
import { describeApiError } from './api/errors'
import { AnswerPanel } from './components/AnswerPanel'
import type { AnswerState } from './components/AnswerPanel'
import { QuestionForm } from './components/QuestionForm'
import { SourceManager } from './components/SourceManager'
import { TechnologyPicker } from './components/TechnologyPicker'
import { useCatalog } from './hooks/useCatalog'
import { useSources } from './hooks/useSources'

export default function App() {
  const { state: catalogState, reload: reloadCatalog } = useCatalog()
  const [technologyId, setTechnologyId] = useState('')
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState<AnswerState>({ kind: 'initial' })

  const { state: sourcesState, reload: reloadSources } = useSources(technologyId || null)

  const answerController = useRef<AbortController | null>(null)
  const lastQuestion = useRef('')

  const selectedTechnology =
    catalogState.kind === 'ready'
      ? (catalogState.technologies.find((technology) => technology.id === technologyId) ?? null)
      : null

  // If a catalog reload removes the current entry, fall back to the unselected screen.
  useEffect(() => {
    if (
      catalogState.kind === 'ready' &&
      technologyId &&
      !catalogState.technologies.some((technology) => technology.id === technologyId)
    ) {
      answerController.current?.abort()
      setTechnologyId('')
      setAnswer({ kind: 'initial' })
    }
  }, [catalogState, technologyId])

  useEffect(() => {
    return () => {
      answerController.current?.abort()
    }
  }, [])

  const handleTechnologyChange = useCallback((nextTechnologyId: string) => {
    answerController.current?.abort()
    setTechnologyId(nextTechnologyId)
    setAnswer({ kind: 'initial' })
  }, [])

  const ask = useCallback(
    async (text: string): Promise<void> => {
      const cleaned = text.trim()
      if (!technologyId || !cleaned) {
        return
      }

      lastQuestion.current = cleaned
      answerController.current?.abort()
      const controller = new AbortController()
      answerController.current = controller
      setAnswer({ kind: 'loading' })

      try {
        const result = await askQuestion(technologyId, cleaned, controller.signal)
        if (!controller.signal.aborted) {
          setAnswer({ kind: 'answer', result })
        }
      } catch (error) {
        if (controller.signal.aborted) {
          return
        }
        if (error instanceof ApiError && error.code === 'NO_INDEXED_DOCUMENTS') {
          setAnswer({ kind: 'no-indexed-docs' })
        } else {
          setAnswer({ kind: 'error', message: describeApiError(error) })
        }
      }
    },
    [technologyId],
  )

  const handleRetry = useCallback(() => {
    if (lastQuestion.current) {
      void ask(lastQuestion.current)
    }
  }, [ask])

  return (
    <main className="app">
      <header className="masthead">
        <div>
          <h1 className="wordmark">DocuMind</h1>
          <p className="tagline">Ask the documentation. See the evidence.</p>
        </div>
        <p className="masthead__note">Answers stay grounded in the sources you index.</p>
      </header>

      <div className="workspace">
        <div className="workspace__main">
          <section className="sheet" aria-labelledby="catalog-heading">
            <div className="sheet__section">
              <div className="panel__header">
                <h2 className="panel__title" id="catalog-heading">
                  Documentation
                </h2>
                <p className="panel__lede">Pick the technology whose documentation to search.</p>
              </div>

              {catalogState.kind === 'loading' && (
                <p className="status-line" role="status">
                  Loading technologies…
                </p>
              )}

              {catalogState.kind === 'error' && (
                <div className="callout callout--danger" role="alert">
                  <p>{catalogState.message}</p>
                  <button type="button" className="button button--quiet" onClick={reloadCatalog}>
                    Try again
                  </button>
                </div>
              )}

              {catalogState.kind === 'ready' && catalogState.technologies.length === 0 && (
                <div className="callout">
                  <p>No technologies are available yet.</p>
                  <p className="hint">Create one through the API, then reload the catalog.</p>
                  <button type="button" className="button button--quiet" onClick={reloadCatalog}>
                    Refresh
                  </button>
                </div>
              )}

              {catalogState.kind === 'ready' && catalogState.technologies.length > 0 && (
                <TechnologyPicker
                  technologies={catalogState.technologies}
                  value={technologyId}
                  onChange={handleTechnologyChange}
                />
              )}
            </div>

            <div className="sheet__section">
              <div className="panel__header">
                <h2 className="panel__title">Ask</h2>
                <p className="panel__lede">
                  Retrieval is limited to the selected technology and its active indexes.
                </p>
              </div>

              <QuestionForm
                question={question}
                onQuestionChange={setQuestion}
                onSubmit={() => void ask(question)}
                disabled={!selectedTechnology}
                loading={answer.kind === 'loading'}
              />

              <AnswerPanel
                state={answer}
                hasTechnology={selectedTechnology !== null}
                onRetry={handleRetry}
              />
            </div>
          </section>
        </div>

        <aside className="workspace__rail">
          {selectedTechnology ? (
            <SourceManager
              key={selectedTechnology.id}
              technologyId={selectedTechnology.id}
              state={sourcesState}
              onReload={reloadSources}
            />
          ) : (
            <section className="panel panel--placeholder" aria-labelledby="sources-placeholder">
              <div className="panel__header">
                <h2 className="panel__title" id="sources-placeholder">
                  Sources
                </h2>
                <p className="panel__lede">Add documentation and follow indexing.</p>
              </div>
              <p className="empty-note">Select a technology to manage its documentation sources.</p>
            </section>
          )}
        </aside>
      </div>
    </main>
  )
}
