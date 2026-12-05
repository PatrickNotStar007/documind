import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { AnswerPanel } from './AnswerPanel'
import type { AnswerState } from './AnswerPanel'
import { makeAnswer, makeAnswerSource } from '../test/api'

function renderPanel(state: AnswerState, hasTechnology = true) {
  const onRetry = vi.fn()
  const view = render(<AnswerPanel state={state} hasTechnology={hasTechnology} onRetry={onRetry} />)
  return { ...view, onRetry }
}

describe('AnswerPanel', () => {
  it('shows the initial state with and without a selected technology', () => {
    const { rerender } = render(
      <AnswerPanel state={{ kind: 'initial' }} hasTechnology={false} onRetry={vi.fn()} />,
    )
    expect(screen.getByText(/select a technology to begin/i)).toBeInTheDocument()

    rerender(<AnswerPanel state={{ kind: 'initial' }} hasTechnology onRetry={vi.fn()} />)
    expect(screen.getByText(/ask a question/i)).toBeInTheDocument()
  })

  it('shows the loading state and marks the region busy', () => {
    renderPanel({ kind: 'loading' })

    expect(screen.getByRole('status')).toHaveTextContent(/searching indexed documentation/i)
    expect(screen.getByRole('region', { name: 'Answer' })).toHaveAttribute('aria-busy', 'true')
  })

  it('renders a complete answer with verified sources and focuses the heading', () => {
    renderPanel({ kind: 'answer', result: makeAnswer() })

    const heading = screen.getByRole('heading', { name: 'Answer' })
    expect(heading).toHaveFocus()
    expect(screen.getByText('Run the installer and open the guide.')).toBeInTheDocument()

    const link = screen.getByRole('link', { name: 'Getting started' })
    expect(link).toHaveAttribute('href', 'https://docs.example.com/start')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByText('Page 3')).toBeInTheDocument()
    expect(screen.getByText('Run the installer from the project root.')).toBeInTheDocument()
  })

  it('renders a partial answer with an explicit limitations block', () => {
    renderPanel({
      kind: 'answer',
      result: makeAnswer({
        answer: 'Installation is covered.',
        limitations: ['Deployment steps are not documented.'],
      }),
    })

    expect(screen.getByText('Partial answer')).toBeInTheDocument()
    expect(screen.getByText(/did not confirm every part/i)).toBeInTheDocument()
    expect(screen.getByText('Deployment steps are not documented.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Getting started' })).toBeInTheDocument()
  })

  it('renders the insufficient-context state without sources', () => {
    renderPanel({
      kind: 'answer',
      result: makeAnswer({
        answer: 'Not enough information was found in the selected documentation.',
        insufficient_context: true,
        limitations: [],
        sources: [],
      }),
    })

    expect(screen.getByRole('heading', { name: 'Not enough context' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Sources' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it('renders the no-indexed-documents state and retries on demand', () => {
    const { onRetry } = renderPanel({ kind: 'no-indexed-docs' })

    expect(screen.getByRole('heading', { name: 'No indexed documentation' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('renders a safe error with a retry button', () => {
    const { onRetry } = renderPanel({
      kind: 'error',
      message: 'The language model is unavailable right now. Try again.',
    })

    expect(screen.getByRole('alert')).toHaveTextContent(
      'The language model is unavailable right now. Try again.',
    )
    expect(screen.queryByText(/stack|trace|exception/i)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('renders model output and citation text without executing HTML', () => {
    const payload = '<img src=x onerror="window.__dsh_xss=1"><script>window.__dsh_xss=1</script>'
    const { container } = renderPanel({
      kind: 'answer',
      result: makeAnswer({
        answer: payload,
        sources: [makeAnswerSource({ quote: payload })],
      }),
    })

    expect(screen.getAllByText(payload)).toHaveLength(2)
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('script')).toBeNull()
    expect((window as unknown as { __dsh_xss?: number }).__dsh_xss).toBeUndefined()
  })
})
