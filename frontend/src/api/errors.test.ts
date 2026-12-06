import { describe, expect, it } from 'vitest'

import { ApiError } from './client'
import { describeApiError } from './errors'

describe('describeApiError', () => {
  it('uses a dedicated safe message for rate limiting', () => {
    const error = new ApiError('backend detail', 'INVALID_INPUT', 429)

    expect(describeApiError(error)).toBe('Too many requests. Wait a moment and try again.')
  })

  it('never echoes the backend message for ordinary errors', () => {
    const error = new ApiError('SECRET-STACK-DETAIL', 'INVALID_INPUT', 400)

    expect(describeApiError(error)).not.toContain('SECRET-STACK-DETAIL')
  })
})
