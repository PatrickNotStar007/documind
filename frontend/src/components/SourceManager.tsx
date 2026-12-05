import { useRef, useState } from 'react'
import type { ChangeEvent, FormEvent } from 'react'

import { describeApiError } from '../api/errors'
import { addUrlSource, reindexSource, uploadSource } from '../api/technologies'
import type { Source, SourceStatus, SourceType } from '../api/types'
import type { SourcesState } from '../hooks/useSources'
import { validateUploadFile } from '../lib/files'
import { normalizeDocumentationUrl, safeHttpUrl } from '../lib/url'

const STATUS_LABELS: Record<SourceStatus, string> = {
  pending: 'Queued',
  processing: 'Indexing',
  ready: 'Indexed',
  failed: 'Failed',
}

const TYPE_LABELS: Record<SourceType, string> = {
  web: 'Web',
  pdf: 'PDF',
  markdown: 'Markdown',
}

type SourceManagerProps = {
  technologyId: string
  state: SourcesState
  onReload: () => Promise<void>
}

function isIndexing(status: SourceStatus): boolean {
  return status === 'pending' || status === 'processing'
}

function formatIndexedAt(value: string | null): string | null {
  if (!value) {
    return null
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return null
  }
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    date,
  )
}

/** Compact source management: add URL, upload, statuses, polling-driven view, re-index. */
export function SourceManager({ technologyId, state, onReload }: SourceManagerProps) {
  const [url, setUrl] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState<'url' | 'upload' | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [reindexingId, setReindexingId] = useState<string | null>(null)
  const [rowError, setRowError] = useState<{ sourceId: string; message: string } | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const handleAddUrl = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    const normalized = normalizeDocumentationUrl(url)
    if (!normalized) {
      setFormError('Enter a full http(s) documentation URL.')
      return
    }

    setFormError(null)
    setNotice(null)
    setBusy('url')
    try {
      await addUrlSource(technologyId, normalized)
      setUrl('')
      setNotice('Source added. Indexing will start shortly.')
      await onReload()
    } catch (error) {
      setFormError(describeApiError(error))
    } finally {
      setBusy(null)
    }
  }

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>): void => {
    const selected = event.target.files?.[0] ?? null
    setNotice(null)
    setFormError(null)

    if (!selected) {
      setFile(null)
      return
    }

    const message = validateUploadFile(selected)
    if (message) {
      setFile(null)
      setFormError(message)
      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
      return
    }
    setFile(selected)
  }

  const handleUpload = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!file) {
      setFormError('Choose a PDF or Markdown file to upload.')
      return
    }
    const message = validateUploadFile(file)
    if (message) {
      setFormError(message)
      return
    }

    setFormError(null)
    setNotice(null)
    setBusy('upload')
    try {
      await uploadSource(technologyId, file)
      setFile(null)
      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
      setNotice('File uploaded. Indexing will start shortly.')
      await onReload()
    } catch (error) {
      setFormError(describeApiError(error))
    } finally {
      setBusy(null)
    }
  }

  const handleReindex = async (source: Source): Promise<void> => {
    setNotice(null)
    setRowError(null)
    setReindexingId(source.id)
    try {
      await reindexSource(source.id)
      setNotice(`Re-index started for “${source.title}”.`)
      await onReload()
    } catch (error) {
      setRowError({ sourceId: source.id, message: describeApiError(error) })
    } finally {
      setReindexingId(null)
    }
  }

  return (
    <section className="panel source-panel" aria-labelledby="source-panel-heading">
      <div className="panel__header">
        <h2 className="panel__title" id="source-panel-heading">
          Sources
        </h2>
        <p className="panel__lede">Add documentation and follow indexing.</p>
      </div>

      <form
        className="source-form"
        aria-label="Add a documentation URL"
        noValidate
        onSubmit={handleAddUrl}
      >
        <div className="field">
          <label htmlFor="source-url">Documentation URL</label>
          <input
            id="source-url"
            type="url"
            inputMode="url"
            placeholder="https://docs.example.com/guide"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            disabled={busy !== null}
            aria-describedby="source-url-hint"
          />
          <p className="hint" id="source-url-hint">
            Public http(s) pages only.
          </p>
        </div>
        <button
          type="submit"
          className="button button--primary button--small"
          disabled={busy !== null || url.trim().length === 0}
        >
          Add URL
        </button>
      </form>

      <form
        className="source-form"
        aria-label="Upload a PDF or Markdown file"
        noValidate
        onSubmit={handleUpload}
      >
        <div className="field">
          <label htmlFor="source-file">PDF or Markdown file</label>
          <input
            id="source-file"
            ref={fileInputRef}
            type="file"
            accept=".pdf,.md,.markdown,application/pdf,text/markdown"
            onChange={handleFileChange}
            disabled={busy !== null}
            aria-describedby="source-file-hint"
          />
          <p className="hint" id="source-file-hint">
            PDF up to 20 MB, Markdown up to 2 MB.
          </p>
        </div>
        <button
          type="submit"
          className="button button--quiet button--small"
          disabled={busy !== null || file === null}
        >
          Upload
        </button>
      </form>

      {formError && (
        <p className="form-message form-message--error" role="alert">
          {formError}
        </p>
      )}
      {notice && (
        <p className="form-message form-message--notice" role="status">
          {notice}
        </p>
      )}

      <div className="source-list">
        {state.kind === 'loading' && (
          <p className="status-line" role="status">
            Loading sources…
          </p>
        )}

        {state.kind === 'error' && (
          <div className="callout callout--danger" role="alert">
            <p>{state.message}</p>
            <button
              type="button"
              className="button button--quiet button--small"
              onClick={() => void onReload()}
            >
              Try again
            </button>
          </div>
        )}

        {state.kind === 'ready' && (
          <>
            {state.refreshError && (
              <p className="form-message form-message--error" role="alert">
                {state.refreshError}
              </p>
            )}
            {state.sources.length === 0 ? (
              <p className="empty-note">
                No sources for this technology yet. Add a URL or upload a document above.
              </p>
            ) : (
              <ul className="source-list__items">
                {state.sources.map((source) => (
                  <SourceRow
                    key={source.id}
                    source={source}
                    reindexing={reindexingId === source.id}
                    error={rowError?.sourceId === source.id ? rowError.message : null}
                    onReindex={() => void handleReindex(source)}
                  />
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </section>
  )
}

type SourceRowProps = {
  source: Source
  reindexing: boolean
  error: string | null
  onReindex: () => void
}

function SourceRow({ source, reindexing, error, onReindex }: SourceRowProps) {
  const sourceUrl = safeHttpUrl(source.source_url)
  const indexedAt = formatIndexedAt(source.last_indexed_at)

  return (
    <li className="source">
      <div className="source__body">
        <p className="source__title">{source.title}</p>
        <p className="source__meta">
          <span className="source__type">{TYPE_LABELS[source.source_type]}</span>
          {sourceUrl && (
            <a href={sourceUrl} target="_blank" rel="noopener noreferrer">
              Open
            </a>
          )}
          {indexedAt && <span>Last indexed {indexedAt}</span>}
        </p>
        {source.status === 'failed' && (
          <p className="source__error">
            Indexing failed. Run Re-index, or check that the source is still available.
          </p>
        )}
        {error && (
          <p className="source__error" role="alert">
            {error}
          </p>
        )}
      </div>

      <div className="source__side">
        <span className={`status status--${source.status}`}>
          <span className="status__dot" aria-hidden="true" />
          {STATUS_LABELS[source.status]}
        </span>
        <button
          type="button"
          className="button button--quiet button--small"
          onClick={onReindex}
          disabled={reindexing || isIndexing(source.status)}
        >
          {reindexing ? 'Starting…' : 'Re-index'}
        </button>
      </div>
    </li>
  )
}
