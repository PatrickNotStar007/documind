import type { FormEvent } from 'react'

// Matches QUESTION_MAX_LENGTH on the backend (an implementation limit, not a SPEC
// requirement). The server validates again.
const QUESTION_MAX_LENGTH = 2000

type QuestionFormProps = {
  question: string
  onQuestionChange: (question: string) => void
  onSubmit: () => void
  disabled: boolean
  loading: boolean
}

/** Question composer. A submit button inside the form keeps Enter-to-send working. */
export function QuestionForm({
  question,
  onQuestionChange,
  onSubmit,
  disabled,
  loading,
}: QuestionFormProps) {
  const canSubmit = !disabled && !loading && question.trim().length > 0

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault()
    if (canSubmit) {
      onSubmit()
    }
  }

  return (
    <form className="question-form" aria-label="Ask a question" onSubmit={handleSubmit}>
      <div className="field">
        <label htmlFor="question">Question</label>
        <input
          id="question"
          type="text"
          value={question}
          onChange={(event) => onQuestionChange(event.target.value)}
          placeholder="How does it work?"
          maxLength={QUESTION_MAX_LENGTH}
          autoComplete="off"
          disabled={disabled}
          aria-describedby="question-hint"
        />
        <p className="hint" id="question-hint">
          One question at a time. Answers cite only indexed documentation.
        </p>
      </div>
      <button type="submit" className="button button--primary" disabled={!canSubmit}>
        {loading ? 'Searching…' : 'Ask'}
      </button>
    </form>
  )
}
