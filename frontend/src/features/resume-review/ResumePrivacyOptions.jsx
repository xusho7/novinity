import { useId } from 'react'

const privacyOptions = [
  {
    value: 'hide',
    title: 'Hide personal information',
    description: 'Replace detected personal details with fictional values before AI analysis.',
    icon: 'M12 22s7-3 7-10V5l-7-3-7 3v7c0 7 7 10 7 10Z M9 12l2 2 4-4',
  },
  {
    value: 'keep',
    title: 'Keep personal information',
    description: 'Use the original resume, including personal details, if you approve sharing it.',
    icon: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z M14 2v6h6 M8 13h8 M8 17h8',
  },
]

export default function ResumePrivacyOptions({ privacy, onChange, disabled }) {
  const id = useId()
  return (
    <fieldset className="recommendation-privacy-options" disabled={disabled}>
      <legend>Personal information</legend>
      <div className="recommendation-privacy-grid">
        {privacyOptions.map(({ value, title, description, icon }) => (
          <label key={value} className="recommendation-privacy-card">
            <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none"
              stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
              <path d={icon} />
            </svg>
            <span className="recommendation-privacy-copy">
              <span id={`${id}-${value}`} className="recommendation-privacy-title">
                {title}
              </span>
              <span id={`${id}-${value}-description`} className="recommendation-privacy-description">
                {description}
                {value === 'hide' && <span className="recommendation-privacy-recommended">Recommended</span>}
              </span>
            </span>
            <input type="radio" name={id} value={value} checked={privacy === value}
              aria-labelledby={`${id}-${value}`}
              aria-describedby={`${id}-${value}-description`}
              onChange={() => onChange(value)} />
          </label>
        ))}
      </div>
    </fieldset>
  )
}
