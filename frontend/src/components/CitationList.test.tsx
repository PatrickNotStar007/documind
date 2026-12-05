import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CitationList } from './CitationList'
import { makeAnswerSource } from '../test/api'

describe('CitationList', () => {
  it('does not turn an unsafe URL into a link', () => {
    render(
      <CitationList
        sources={[makeAnswerSource({ title: 'Unsafe', url: 'javascript:alert(1)' })]}
      />,
    )

    expect(screen.getByText('Unsafe')).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it('renders an uploaded-file citation without a link', () => {
    render(
      <CitationList
        sources={[makeAnswerSource({ title: 'handbook.md', url: null, page: null })]}
      />,
    )

    expect(screen.getByText('handbook.md')).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
    expect(screen.queryByText(/page/i)).not.toBeInTheDocument()
  })
})
