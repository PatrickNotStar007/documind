import type { Technology } from '../api/types'

type TechnologyPickerProps = {
  technologies: Technology[]
  value: string
  onChange: (technologyId: string) => void
  disabled?: boolean
}

/** Single technology selector; retrieval is scoped to the chosen entry (FR-01). */
export function TechnologyPicker({
  technologies,
  value,
  onChange,
  disabled = false,
}: TechnologyPickerProps) {
  const selected = technologies.find((technology) => technology.id === value)

  return (
    <div className="field">
      <label htmlFor="technology">Technology</label>
      <select
        id="technology"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
      >
        <option value="">Select a technology</option>
        {technologies.map((technology) => (
          <option key={technology.id} value={technology.id}>
            {technology.name}
          </option>
        ))}
      </select>
      {selected?.description && <p className="hint">{selected.description}</p>}
    </div>
  )
}
