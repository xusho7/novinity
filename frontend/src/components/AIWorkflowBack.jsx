export default function AIWorkflowBack({ onBack, disabled = false }) {
  const content = (
    <>
      <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="m12 19-7-7 7-7M5 12h14" />
      </svg>
      Back
    </>
  )

  return (
    <div className="ai-workflow-navigation">
      {onBack || disabled
        ? <button type="button" className="ai-workflow-back" onClick={onBack} disabled={disabled}>{content}</button>
        : <a className="ai-workflow-back" href="#/ai-career-assistant">{content}</a>}
    </div>
  )
}
