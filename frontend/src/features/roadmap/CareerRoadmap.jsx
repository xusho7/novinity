import { useEffect, useId, useRef, useState } from 'react'

const actionLabels = {
  practice: 'Practice',
  clarify_evidence: 'Clarify evidence',
  gain_professional_experience: 'Gain professional experience',
  pursue_verify_credential: 'Pursue or verify a credential',
  interview_application_preparation: 'Interview or application preparation',
}

const evidenceLabels = {
  demonstrated: 'Fully demonstrated',
  partially_demonstrated: 'Partially demonstrated',
  not_evidenced: 'Not established by the resume',
}

function RoadmapConsentSummary({ snapshot }) {
  const keywordMatch = snapshot.basis === 'skill_keywords'
  return (
    <>
      <p><strong>Job title:</strong> {snapshot.position}</p>
      {snapshot.company && <p><strong>Company:</strong> {snapshot.company}</p>}
      {snapshot.demonstrated_context?.length > 0 && (
        <p><strong>{keywordMatch ? 'Skills mentioned in your resume' : 'Demonstrated requirements'}:</strong> {snapshot.demonstrated_context.join(' · ')}</p>
      )}
      {keywordMatch && snapshot.posting_topics?.length > 0 && (
        <p><strong>Topics from the posting:</strong> {snapshot.posting_topics.join(' · ')}</p>
      )}
    </>
  )
}

const isRoadmapText = (value) => typeof value === 'string' && value.trim().length > 0

function isCategorizedPlan(plan) {
  return Array.isArray(plan.projects) && plan.projects.length >= 1 && plan.projects.length <= 3 &&
    plan.projects.every((project) => project && [project.title, project.description, project.learning_outcome].every(isRoadmapText)) &&
    Array.isArray(plan.skills) && plan.skills.length >= 1 && plan.skills.length <= 5 &&
    plan.skills.every((skill) => skill && [skill.name, skill.why_useful].every(isRoadmapText) &&
      (skill.optional_certification === null || isRoadmapText(skill.optional_certification)))
}

function RoadmapCategories({ plan, id }) {
  // Old and new responses have no project-to-skill field. Tag only exact skill names
  // that the project text explicitly mentions.
  const skills = plan.skills.map(({ name }) => ({
    name,
    mention: new RegExp(
      `(?<![\\p{L}\\p{N}_])${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}\\p{N}_])`, 'iu',
    ),
  }))

  return (
    <div className="roadmap-categories">
      <section className="roadmap-category" aria-labelledby={`${id}-skills`}>
        <h6 id={`${id}-skills`}>Skills &amp; Certifications</h6>
        <ul className="roadmap-category-items" role="list">
          {plan.skills.map((skill, index) => (
            <li key={index}>
              <strong className="roadmap-item-title">{skill.name}</strong>
              <p className="roadmap-item-copy">{skill.why_useful}</p>
              {skill.optional_certification && (
                <div className="roadmap-certification">
                  <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none"
                    stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="8" r="5" />
                    <path d="m8.5 12-2 8 5.5-3 5.5 3-2-8" />
                  </svg>
                  <div>
                    <strong>Optional certification:</strong>
                    <p>{skill.optional_certification}</p>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      </section>
      <section className="roadmap-category" aria-labelledby={`${id}-projects`}>
        <h6 id={`${id}-projects`}>Project Suggestions</h6>
        <ul className="roadmap-category-items" role="list">
          {plan.projects.map((project, index) => {
            const text = [project.title, project.description, project.learning_outcome].join('\n')
            const practiced = skills.filter(({ mention }) => mention.test(text))
            return (
              <li key={index}>
                <strong className="roadmap-item-title">{project.title}</strong>
                <p className="roadmap-item-copy">{project.description}</p>
                {practiced.length > 0 && (
                  <div className="roadmap-project-detail">
                    <strong>Skills practiced</strong>
                    <ul className="roadmap-project-tags discovery-skill-tags" aria-label="Skills practiced" role="list">
                      {practiced.map(({ name }, tagIndex) => <li key={tagIndex}>{name}</li>)}
                    </ul>
                  </div>
                )}
                <p className="roadmap-project-detail">
                  <strong>Learning outcome:</strong> {project.learning_outcome}
                </p>
              </li>
            )
          })}
        </ul>
      </section>
    </div>
  )
}

export default function CareerRoadmap({ snapshot, account, mode, onStale, onExpired, active = true, compact = false,
  keywordMatch = false, localSkills }) {
  const enabled = mode !== 'disabled'
  const id = useId()
  const [consent, setConsent] = useState(null)
  const [plan, setPlan] = useState(null)
  const [localPlan, setLocalPlan] = useState(false)
  const [fallbackAvailable, setFallbackAvailable] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(null)
  const planHeading = useRef(null)
  const trigger = useRef(null)
  const dialog = useRef(null)

  useEffect(() => () => pending.current?.abort(), [])
  useEffect(() => {
    if (!active) setConsent(null)
    else if (consent) dialog.current?.showModal()
  }, [active, consent])
  useEffect(() => { if (expanded) planHeading.current?.focus() }, [expanded])

  function closeConsent() {
    dialog.current?.close()
    setConsent(null)
    trigger.current?.focus()
  }

  async function run(work) {
    if (!enabled || pending.current) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setError('')

    async function post(action, body = {}) {
      const response = await account.request(`/resume/workflow/matching/roadmap/${action}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...snapshot, ...body }),
        signal: controller.signal,
      }).catch(() => { throw Object.assign(new Error('Could not reach Novinity.'), { localFallback: true }) })
      const data = await response.json().catch(() => null)
      controller.signal.throwIfAborted()
      if (response.status === 410) {
        onExpired()
        throw new Error()
      }
      if (response.status === 409) {
        onStale()
        throw new Error()
      }
      if (response.status === 403) {
        throw new Error('Roadmap consent expired or was used. Select Generate My Roadmap to review and approve again.')
      }
      if (response.status === 503) {
        throw Object.assign(new Error('AI roadmap generation is currently unavailable.'), { localFallback: true })
      }
      if (!response.ok || !data) {
        throw Object.assign(new Error(response.status === 504 ? 'AI roadmap generation timed out.'
          : 'Could not complete your roadmap.'), { localFallback: response.status >= 500 })
      }
      return data
    }

    try {
      await work(post)
    } catch (failure) {
      if (!controller.signal.aborted && failure.message) {
        setError(failure.message)
        if (localSkills && failure.localFallback) setFallbackAvailable(true)
      }
    } finally {
      pending.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  function displayPlan(data) {
    if (!isCategorizedPlan(data) && (!data.requirements || !Array.isArray(data.steps) || data.steps.length < (keywordMatch ? 3 : 1) || data.steps.length > 5 ||
      !data.steps.every((step) => step && Object.hasOwn(actionLabels, step.action_type) &&
        Number.isInteger(step.requirement_ref) && step.requirement_ref >= 1 &&
        typeof step.action === 'string' && typeof step.why_it_matters === 'string' &&
        (step.practical_next_step === null || typeof step.practical_next_step === 'string')))) {
      throw new Error('The roadmap response was unusable. Select Generate My Roadmap to try again.')
    }
    setPlan(data)
    setExpanded(true)
  }

  function generateLocal() {
    setLocalPlan(true)
    setError('')
  }

  function generate() {
    if (!enabled && localSkills) return generateLocal()
    return run(async (post) => {
      const data = await post('prepare')
      if (!keywordMatch && data.consent_covered === true) {
        displayPlan(await post('analyze-covered'))
      } else {
        let details
        try {
          if (typeof data.outgoing_text === 'string') details = JSON.parse(data.outgoing_text)
        } catch {
          throw new Error('The roadmap privacy details are unavailable. Please try again.')
        }
        if (!details || typeof details.position !== 'string' ||
          (details.basis !== 'skill_keywords' && typeof details.match_category !== 'string') ||
          (details.demonstrated_context !== undefined && (!Array.isArray(details.demonstrated_context) ||
            details.demonstrated_context.some((item) => typeof item !== 'string'))) ||
          (details.posting_topics !== undefined && (!Array.isArray(details.posting_topics) ||
            details.posting_topics.some((item) => typeof item !== 'string'))) ||
          !Array.isArray(details.requirements) || !details.requirements.every((item) => item &&
            typeof item.requirement === 'string' && Object.hasOwn(evidenceLabels, item.evidence_status) &&
            Array.isArray(item.constraints) && item.constraints.every((value) => typeof value === 'string') &&
            (item.resume_excerpt === undefined || typeof item.resume_excerpt === 'string'))) {
          throw new Error('The roadmap privacy details are unavailable. Please try again.')
        }
        setConsent({ exactText: data.outgoing_text, details })
      }
    })
  }

  function confirm() {
    if (!consent || pending.current) return
    const { exactText } = consent
    closeConsent()
    return run(async (post) => {
      const data = await post('approve', { outgoing_text: exactText })
      if (typeof data.approval_token !== 'string' || !data.approval_token) {
        throw new Error('Could not confirm roadmap consent. Select Generate My Roadmap to try again.')
      }
      displayPlan(await post('analyze', { approval_token: data.approval_token }))
    })
  }

  const categorized = plan && isCategorizedPlan(plan)

  return (
    <section className={compact ? 'matching-roadmap matching-roadmap-compact' : 'matching-roadmap'}
      aria-label={compact ? 'Personalized career roadmap' : undefined} aria-labelledby={compact ? undefined : `${id}-heading`}>
      {!compact && <h4 id={`${id}-heading`}>Personalized career roadmap</h4>}
      {!compact && <p>Plan your next steps for this job.</p>}
      {!enabled && !localSkills && <p>Roadmap generation is currently unavailable.</p>}
      {busy && <p role="status">Generating your roadmap…</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {!plan && !localPlan && (fallbackAvailable
        ? <button type="button" disabled={busy} onClick={generateLocal}>Generate Local Roadmap</button>
        : <button type="button" ref={trigger} disabled={(!enabled && !localSkills) || busy} onClick={generate}>Generate My Roadmap</button>)}
      {localPlan && <div>
        <p><strong>Local roadmap (non-AI)</strong></p>
        <ol>
          {localSkills.length ? localSkills.map((skill) => (
            <li key={skill}>Review the basics of <strong>{skill}</strong>, then build a small example that uses it. Add a test or note explaining what you learned.</li>
          )) : <li>Review the original posting, then choose a relevant practice project and document how you built and tested it.</li>}
          <li>Prepare a short explanation of your project and update your resume with skills you can demonstrate.</li>
        </ol>
      </div>}
      {plan && <button type="button" aria-expanded={expanded} aria-controls={`${id}-steps`}
        onClick={() => setExpanded(!expanded)}>View My Roadmap</button>}
      {active && consent && (
        <dialog ref={dialog} className="recommendation-confirm-dialog" aria-labelledby={`${id}-consent`}
          onCancel={(event) => { event.preventDefault(); closeConsent() }}>
          <h5 id={`${id}-consent`}>Share assessment details for your roadmap?</h5>
          <p>{mode === 'mock' ? 'This local test uses a mock response and sends nothing externally.' :
            keywordMatch ? 'NVIDIA will receive the job title, company, and skill keywords. The resume and full posting are not shared for this roadmap.' :
              'To build your roadmap, NVIDIA will receive this job’s match details and any supporting resume excerpts.'}</p>
          <RoadmapConsentSummary snapshot={consent.details} />
          <div className="resume-actions resume-navigation">
            <button type="button" className="resume-secondary" autoFocus onClick={closeConsent}>Cancel</button>
            <button type="button" disabled={busy} onClick={confirm}>Allow and Generate</button>
          </div>
        </dialog>
      )}
      {plan && (
        <div id={`${id}-steps`} hidden={!expanded}>
          <h5 ref={planHeading} tabIndex={-1} className={categorized ? 'roadmap-results-heading' : undefined}>
            {categorized ? 'Your Career Roadmap' : keywordMatch ? 'Your action plan' : 'Your roadmap steps'}
          </h5>
          {categorized && <p className="roadmap-results-subtitle">Skills to build and projects to practice for this role.</p>}
          {!keywordMatch && <p>Missing resume evidence does not mean you lack a skill. Practice can help you demonstrate a skill, but cannot replace required professional experience, minimum duration, or credentials.</p>}
          {categorized ? <RoadmapCategories plan={plan} id={id} /> : <ol className="roadmap-step-list">
            {plan.steps.map((step, index) => (
              <li key={index}>
                <h6>{step.action}</h6>
                {keywordMatch ? <p>{step.practical_next_step || step.why_it_matters}</p> : (
                  <>
                    <p className="roadmap-action-type">{actionLabels[step.action_type]}</p>
                    <p><strong>Job requirement:</strong>{' '}
                      {plan.requirements[step.requirement_ref] ?? `Unknown reference (${step.requirement_ref})`}</p>
                    <p><strong>Why it matters:</strong> {step.why_it_matters}</p>
                    {step.practical_next_step && <p><strong>Next step:</strong> {step.practical_next_step}</p>}
                  </>
                )}
              </li>
            ))}
          </ol>}
        </div>
      )}
    </section>
  )
}
