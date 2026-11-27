import AIWorkflowBack from '../../components/AIWorkflowBack.jsx'
import { useEffect, useRef, useState } from 'react'
import JobRecommendationsResults from './JobRecommendationsResults.jsx'
import ResumePrivacyOptions from '../resume-review/ResumePrivacyOptions.jsx'
import PrivacyFindings from '../resume-review/PrivacyFindings.jsx'
import { choosePrivacyFinding, createRecommendationDraft, parsePrivacyFindings } from '../resume-review/privacyFindings.js'
import { editDraft } from '../resume-review/resumeDraft.js'
import { resumeUiText, analysisMode, requestJobRecommendations } from '../../services/resumeAnalysis.js'

const path = '/resume/workflow/recommendations'
const resultsPath = '#/ai-career-assistant/resume-analysis/results'
const formPath = '#/ai-career-assistant/resume-analysis'

export default function RecommendationWorkflow({ account, active, showResults }) {
  const mode = analysisMode(import.meta.env, 'resume-analysis')
  const [privacy, setPrivacy] = useState('hide')
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [draft, setDraft] = useState({ text: '', items: [] })
  const [manualSource, setManualSource] = useState(null)
  const draftVersion = useRef(0)
  const [confirming, setConfirming] = useState(false)
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const pending = useRef(false)
  const dialog = useRef(null)
  const goBackButton = useRef(null)
  const uploadField = useRef(null)
  const reviewHeading = useRef(null)
  const generateButton = useRef(null)
  const resultHeading = useRef(null)

  useEffect(() => {
    if (!active) setConfirming(false)
    else if (confirming && dialog.current && !dialog.current.open) {
      dialog.current.showModal()
      goBackButton.current?.focus()
    }
  }, [active, confirming])
  useEffect(() => {
    if (preview && !showResults) reviewHeading.current?.focus()
  }, [preview?.session_id, showResults])
  useEffect(() => {
    if (showResults) resultHeading.current?.focus()
  }, [showResults])

  async function post(url, data) {
    const multipart = data instanceof FormData
    const response = await account.request(url, {
      method: 'POST',
      headers: multipart ? undefined : { 'Content-Type': 'application/json' },
      body: multipart ? data : JSON.stringify(data),
    })
    if (response.status === 204) return null
    const body = await response.json().catch(() => null)
    if (!response.ok || !body) {
      throw Object.assign(new Error(typeof body?.detail === 'string' ? body.detail : 'Could not complete the resume request.'),
        { status: response.status })
    }
    return body
  }

  function clearPreview() {
    if (preview) post(`${path}/close`, { session_id: preview.session_id }).catch(() => {})
    setPreview(null)
    setDraft({ text: '', items: [] })
    setManualSource(null)
    draftVersion.current = 0
    setConfirming(false)
    setResult(null)
    setError('')
  }

  async function upload(event) {
    event.preventDefault()
    if (!file || pending.current) return
    clearPreview()
    if (file.size > 5 * 1024 * 1024) {
      setError('Choose a PDF smaller than 5 MB.')
      return
    }
    pending.current = true
    setBusy('Preparing your resume…')
    try {
      const form = new FormData()
      form.append('file', file)
      const extracted = await post('/resume/extract', form)
      const { extracted_text } = extracted
      try {
        await loadPreview(extracted_text)
      } catch (failure) {
        if (failure.status === 503) setManualSource(extracted_text)
        throw failure
      }
    } catch (failure) {
      setError(failure.message)
    } finally {
      pending.current = false
      setBusy('')
    }
  }

  async function loadPreview(extractedText, manual = false) {
    const outgoing = await post(`${path}/preview`, { extracted_text: extractedText, privacy, manual })
    if (privacy === 'hide' && !manual) parsePrivacyFindings(outgoing.findings, extractedText)
    setPreview({ ...outgoing, manual })
    setDraft(manual || privacy === 'keep' ? { text: outgoing.outgoing_text, items: [] }
      : createRecommendationDraft(outgoing.findings, extractedText, outgoing.outgoing_text, true))
    setManualSource(null)
  }

  async function editManually() {
    if (manualSource === null || pending.current) return
    pending.current = true
    setBusy('Preparing your resume for manual editing…')
    setError('')
    try {
      await loadPreview(manualSource, true)
    } catch (failure) {
      setError(failure.message)
    } finally {
      pending.current = false
      setBusy('')
    }
  }

  function returnToUpload({ keepFile = false } = {}) {
    clearPreview()
    if (!keepFile) setFile(null)
    requestAnimationFrame(() => uploadField.current?.focus())
  }

  function cancelConfirmation() {
    dialog.current?.close()
    setConfirming(false)
    generateButton.current?.focus()
  }

  async function prepareConfirmation() {
    if (!preview || !draft.text.trim() || pending.current || mode === 'disabled') return
    setError('')
    if (draft.text === preview.outgoing_text && draftVersion.current === preview.version) {
      setConfirming(true)
      return
    }
    pending.current = true
    setBusy('Preparing your edited resume…')
    const version = ++draftVersion.current
    try {
      await post(`${path}/draft`, {
        session_id: preview.session_id, version, outgoing_text: draft.text, privacy,
      })
      setPreview({ ...preview, version, outgoing_text: draft.text })
      setConfirming(true)
    } catch (failure) {
      setError(failure.status === 410 ? 'This review expired. Go back to upload and review your resume again.' : failure.message)
    } finally {
      pending.current = false
      setBusy('')
    }
  }

  async function approveAndGenerate() {
    if (!preview || !confirming || !dialog.current?.open || pending.current || mode === 'disabled') return
    pending.current = true
    setConfirming(false)
    setBusy('Finding suitable job titles…')
    setError('')
    try {
      const outgoing = { session_id: preview.session_id, version: preview.version, outgoing_text: preview.outgoing_text }
      const approval = await post(`${path}/approve`, outgoing)
      const response = await requestJobRecommendations({ ...outgoing, approval_token: approval.approval_token },
        account.request, 'recommendations/analyze')
      setResult(response.recommendations)
      window.location.hash = resultsPath
    } catch (failure) {
      if (failure.status === 410) {
        returnToUpload()
        setError('This review expired. Upload your resume again to continue.')
      } else {
        setError(failure.message)
      }
    } finally {
      pending.current = false
      setBusy('')
    }
  }

  if (showResults) return (
    <>
      <h1 ref={resultHeading} tabIndex={-1}>AI Job Recommendations</h1>
      <AIWorkflowBack disabled={!!busy} />
      {result ? (
        <>
          <JobRecommendationsResults recommendations={result} mock={mode === 'mock'} />
          <div className="resume-actions resume-navigation">
            <button type="button" className="job-recommendations-start" onClick={() => {
              clearPreview()
              setFile(null)
              setPrivacy('hide')
              window.location.hash = formPath
            }}>Start a New Analysis</button>
          </div>
        </>
      ) : <a href={formPath}>Start a resume review</a>}
    </>
  )

  return (
    <>
      <AIWorkflowBack disabled={!!busy} onBack={preview ? () => returnToUpload({ keepFile: true }) : undefined} />
      <section className="resume-review" aria-labelledby="recommendation-privacy-heading">
        <div className="resume-panel">
          <h2 id="recommendation-privacy-heading">{preview ? 'Review your resume' : 'Upload your resume'}</h2>
          {error && <p className="error" role="alert">{resumeUiText(error)}</p>}
          {busy && <p role="status">{busy}</p>}
          {!preview && (
            <form onSubmit={upload}>
              <label htmlFor="resume-analysis-file">PDF resume (up to 5 MB)</label>
              <input ref={uploadField} id="resume-analysis-file" type="file" accept=".pdf,application/pdf" disabled={!!busy}
                onChange={(event) => { setError(''); setManualSource(null); setFile(event.target.files[0] ?? null) }} />
              {file && <p className="resume-selected-file">Selected PDF: {file.name}</p>}
              <ResumePrivacyOptions privacy={privacy} onChange={(value) => {
                setPrivacy(value)
                setManualSource(null)
                setError('')
              }} disabled={!!busy} />
              <div className="resume-actions">
                <button disabled={!file || !!busy}>{manualSource === null ? 'Upload and Review' : 'Retry privacy review'}</button>
                {manualSource !== null && <button type="button" className="resume-secondary" disabled={!!busy}
                  onClick={editManually}>Edit manually</button>}
              </div>
            </form>
          )}
          {preview && (
            <section aria-labelledby="recommendation-outgoing-heading">
              <h3 id="recommendation-outgoing-heading" ref={reviewHeading} tabIndex={-1}>
                {preview.manual ? 'Manual privacy review' : privacy === 'hide' ? 'Privacy-protected resume' : 'Original resume'}
              </h3>
              {preview.manual && privacy === 'hide' &&
                <p>GLiNER did not review this draft. Remove any personal details you do not want to share.</p>}
              <PrivacyFindings draft={draft} disabled={!!busy} editorId="recommendation-resume-draft"
                onEdit={(text) => {
                  setError('')
                  setDraft((current) => editDraft(current, text))
                }}
                onChoose={(index, replace) => setDraft((current) => choosePrivacyFinding(current, index, replace))} />
              {mode === 'disabled' && <p>AI Job Recommendations are currently unavailable.</p>}
              <div className="resume-actions">
                <button ref={generateButton} type="button" disabled={!!busy || !draft.text.trim() || mode === 'disabled'}
                  onClick={prepareConfirmation}>Generate AI Job Recommendations</button>
                <button type="button" className="resume-secondary" disabled={!!busy} onClick={() => returnToUpload({ keepFile: true })}>
                  Back to Upload
                </button>
              </div>
            </section>
          )}
          {active && confirming && (
            <dialog ref={dialog} className="recommendation-confirm-dialog recommendation-resume-confirm-dialog"
              aria-labelledby="recommendation-consent" aria-describedby="recommendation-consent-message recommendation-consent-provider"
              onCancel={(event) => { event.preventDefault(); cancelConfirmation() }}>
              <h3 id="recommendation-consent">Confirm your resume</h3>
              <p id="recommendation-consent-message">{privacy === 'hide'
                ? 'Use your reviewed resume with approved privacy changes to generate job recommendations?'
                : 'Use your original resume, including personal information, to generate job recommendations?'}</p>
              <p id="recommendation-consent-provider">NVIDIA will receive your reviewed resume text, including any personal information still visible.</p>
              {mode === 'mock' && <p>This local test uses a mock response and sends nothing to NVIDIA.</p>}
              <div className="resume-actions">
                <button ref={goBackButton} type="button" className="resume-secondary" onClick={cancelConfirmation}>Go Back</button>
                <button type="button" onClick={approveAndGenerate}>Confirm and Generate Recommendations</button>
              </div>
            </dialog>
          )}
        </div>
      </section>
    </>
  )
}
