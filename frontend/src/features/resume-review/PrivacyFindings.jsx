import { useRef, useState } from 'react'
import { reviewDraftSegments } from './privacyFindings.js'

export default function PrivacyFindings({ draft, onEdit, onChoose, disabled, editorId }) {
  const [editing, setEditing] = useState(false)
  const [selected, setSelected] = useState(null)
  const editor = useRef(null)
  const preview = useRef(null)
  const keepButton = useRef(null)
  const segments = editing ? [] : reviewDraftSegments(draft)
  const canChoose = segments.some((segment) => segment.index !== undefined && segment.index === selected)

  function toggleEditing() {
    setSelected(null)
    setEditing(!editing)
    requestAnimationFrame(() => (editing ? preview : editor).current?.focus())
  }

  function choose(replace) {
    onChoose(selected, replace)
    setSelected(null)
    requestAnimationFrame(() => preview.current?.focus())
  }

  return (
    <div className="resume-inline-review">
      <div className="resume-actions">
        <button type="button" className="resume-secondary" disabled={disabled} onClick={toggleEditing}>
          {editing ? 'Done editing' : 'Edit resume'}
        </button>
        {canChoose && (
          <div role="group" aria-label="Review" className="resume-inline-actions">
            <span>Review</span>
            <button ref={keepButton} type="button" className="resume-secondary" disabled={disabled}
              onClick={() => choose(false)}>Keep</button>
            <button type="button" className="resume-secondary" disabled={disabled} onClick={() => choose(true)}>Replace</button>
          </div>
        )}
      </div>
      {editing ? (
        <textarea ref={editor} id={editorId} className="resume-text" rows={12} aria-label="Edit outgoing resume"
          value={draft.text} disabled={disabled} onChange={(event) => onEdit(event.target.value)} />
      ) : (
        <pre ref={preview} className="resume-text" tabIndex={0} aria-label="Exact resume text">
          {segments.map((segment, i) => segment.index === undefined ? segment.text : (
            <button key={i} type="button" className="resume-review-highlight" title="Review"
              aria-label={`Review ${segment.text}`} aria-pressed={selected === segment.index} disabled={disabled}
              onClick={() => {
                const next = selected === segment.index ? null : segment.index
                setSelected(next)
                if (next !== null) requestAnimationFrame(() => keepButton.current?.focus())
              }}>
              {segment.text}
            </button>
          ))}
        </pre>
      )}
    </div>
  )
}
