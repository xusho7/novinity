import { frontendSetting } from '../../services/novinityConfig.js'
import AIWorkflowBack from '../../components/AIWorkflowBack.jsx'
import { useEffect, useRef, useState } from 'react'
import CityRegionPicker from './CityRegionPicker.jsx'
import CareerRoadmap from '../roadmap/CareerRoadmap.jsx'
import ResumePrivacyOptions from '../resume-review/ResumePrivacyOptions.jsx'
import PrivacyFindings from '../resume-review/PrivacyFindings.jsx'
import { choosePrivacyFinding, createRecommendationDraft, parsePrivacyFindings } from '../resume-review/privacyFindings.js'
import { editDraft } from '../resume-review/resumeDraft.js'
import { resumeUiText, analysisMode } from '../../services/resumeAnalysis.js'

const endpoint = '/resume/workflow/discovery'
const regionNames = new Intl.DisplayNames(['en'], { type: 'region', fallback: 'none' })
const countryCodes = ('AD AE AF AG AI AL AM AO AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ ' +
  'CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR ' +
  'GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP ' +
  'KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ ' +
  'NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ ' +
  'TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW').split(' ')
const countries = countryCodes.map((value) => ({ value, label: regionNames.of(value) ?? value }))
  .sort((a, b) => a.label.localeCompare(b.label))

const assessmentBarriers = {
  assessment_safety: 'The description contains content that could not be processed safely.',
  privacy_cleanup: 'Personal details could not be removed without changing the identified mandatory skills.',
  insufficient_skills: 'Insufficient skill data. The posting does not clearly identify mandatory technical skills.',
  relevance: 'The role is outside the job categories supported by this resume.',
  experience: 'The posting targets a more advanced experience level than this resume establishes.',
}

function SkillTags({ label, skills, empty, develop = false }) {
  return (
    <div className={develop ? 'discovery-skill-group discovery-skill-group-develop' : 'discovery-skill-group'}>
      <h4>{label}</h4>
      {skills.length ? (
        <ul className="discovery-skill-tags" aria-label={label} role="list">
          {skills.map((skill) => <li key={skill}>{skill}</li>)}
        </ul>
      ) : <p>{empty}</p>}
    </div>
  )
}

function RecommendationDetails({ job }) {
  const matched = job.matched_skills ?? []
  const missing = job.missing_skills ?? []
  const preferred = (job.preferred_qualifications ?? []).filter((label) => label !== 'Alternative qualifications')
  return (
    <>
      <div>
        <h4>Why this job?</h4>
        <p>{matched.length
          ? 'The role aligns with your resume and lists skills you’ve included.'
          : 'The role aligns with the job categories identified from your resume.'}</p>
      </div>
      {job.qualification_details_limited ? <p>The posting does not clearly identify required technical skills. Check the original listing before applying.</p> : (
        <div className="discovery-skill-groups">
          <SkillTags label="Skills found in your resume" skills={matched} empty="None identified" />
          <SkillTags label="Skills to develop" skills={missing} empty="None among the required skills identified" develop />
          {missing.length > 0 && <p className="discovery-skill-note">These skills weren’t evidenced in your resume.</p>}
        </div>
      )}
      {job.qualifications_to_check?.length > 0 &&
        <p><strong>Other required qualifications to verify:</strong> {job.qualifications_to_check.join(' · ')}. Check the listing for details.</p>}
      {job.preferred_skills?.length > 0 &&
        <SkillTags label="Preferred skills" skills={job.preferred_skills} />}
      {preferred.length > 0 &&
        <p><strong>Preferred qualifications to check in the posting:</strong> {preferred.join(' · ')}</p>}
    </>
  )
}

function RoadmapJobHeading({ job, headingRef }) {
  const arrangement = job.title.match(/\s+\(((?:hybrid|remote|on[- ]?site)(?:\s+[-–—]\s+[^()]+)?)\)$/i)
  const title = arrangement ? job.title.slice(0, arrangement.index) : job.title
  return (
    <header className="discovery-roadmap-header">
      <h1 ref={headingRef} tabIndex={-1}>{title} Career Roadmap</h1>
      <p className="discovery-result-meta">
        <span>{job.company}</span>
        {job.location && <span>{job.location}</span>}
        {arrangement && <span>{arrangement[1]}</span>}
      </p>
    </header>
  )
}

function PostingLink({ job, action = false }) {
  return job.url && (
    <a className={action ? 'ai-workflow-back' : undefined} href={job.url} target="_blank" rel="noopener noreferrer">
      {action ? 'Open Job Posting' : 'Open job posting'}
    </a>
  )
}

function PostingListings({ title, jobs, describe }) {
  if (!jobs.length) return null
  return (
    <section aria-label={title}>
      <h3>{title}</h3>
      <ul className="discovery-listing-links">
        {jobs.map((job) => (
          <li key={job.id ?? job.title + job.company} className="recommendation-card discovery-listing-card">
            <strong>{job.title}</strong>
            <p>{job.company}{job.location && ` · ${job.location}`}</p>
            {describe && <p>{describe(job)}</p>}
            <PostingLink job={job} />
          </li>
        ))}
      </ul>
    </section>
  )
}

export default function JobDiscovery({ account, active, roadmapRank, roadmapPath, resultsPath }) {
  const demo = import.meta.env.DEV && ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)
    && new URLSearchParams(window.location.search).get('demo') === 'jobs'
  const demoNvidia = demo && frontendSetting(import.meta.env, 'DEV_DEMO_NVIDIA_ROADMAP') === 'true'
    && new URLSearchParams(window.location.search).get('nvidia-roadmap') === '1'
  const mode = demo ? 'demo' : analysisMode(import.meta.env, 'job-discovery')
  const roadmapMode = analysisMode(import.meta.env, 'job-roadmap')
  const [country, setCountry] = useState('JP')
  const [useDefaultLocation, setUseDefaultLocation] = useState(true)
  const [location, setLocation] = useState(null)
  const [privacy, setPrivacy] = useState('hide')
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [draft, setDraft] = useState({ text: '', items: [] })
  const [manualSource, setManualSource] = useState(null)
  const draftVersion = useRef(0)
  const [report, setReport] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [searchError, setSearchError] = useState('')
  const [searchSpent, setSearchSpent] = useState(false)
  const pending = useRef(false)
  const resultsHeading = useRef(null)
  const uploadField = useRef(null)
  const reviewHeading = useRef(null)
  const searchDialog = useRef(null)
  const roadmapHeading = useRef(null)
  useEffect(() => { if (active && report && roadmapRank === null) resultsHeading.current?.focus() }, [active, report, roadmapRank])
  useEffect(() => { if (active && roadmapRank !== null) roadmapHeading.current?.focus() }, [active, roadmapRank])
  useEffect(() => {
    if (!active || roadmapRank !== null) return
    if (preview && !report) reviewHeading.current?.focus()
  }, [active, roadmapRank, preview, report])

  async function post(path, data) {
    const multipart = data instanceof FormData
    const demoQuery = demoNvidia && [endpoint + '/search', endpoint + '/close'].includes(path)
      ? '?demo=true&demo_nvidia=true' : '?demo=true'
    const response = await account.request(demo && path.startsWith(endpoint) ? path + demoQuery : path, {
      method: 'POST',
      headers: multipart ? undefined : { 'Content-Type': 'application/json' },
      body: multipart ? data : JSON.stringify(data),
    })
    if (response.status === 204) return null
    const body = await response.json().catch(() => null)
    if (!response.ok || !body) {
      const message = response.status === 429
        ? body?.detail === 'Too many active resume reviews. Close a review or try again later.'
          ? 'Too many active reviews or roadmaps. Close an old review or try again in a few minutes.'
          : 'Too many requests right now. Wait a minute and try again.'
        : typeof body?.detail === 'string' ? body.detail : 'The request could not be completed.'
      const error = new Error(message)
      error.searchDetail = body?.detail
      error.status = response.status
      throw error
    }
    return body
  }

  async function run(message, action) {
    if (pending.current || mode === 'disabled') return
    pending.current = true
    setError('')
    setBusy(message)
    try {
      await action()
    } catch (failure) {
      setError(failure.message || 'Could not finish this step. Try starting a new search.')
    } finally {
      pending.current = false
      setBusy('')
    }
  }

  function reset({ keepFile = false } = {}) {
    if (preview) post(endpoint + '/close', {
      session_id: preview.session_id, roadmap_sessions: report?.results.flatMap((job) => job.roadmap.session_id ? [job.roadmap.session_id] : []) ?? [],
    }).catch(() => {})
    if (!keepFile) setFile(null)
    setPreview(null)
    setDraft({ text: '', items: [] })
    setManualSource(null)
    draftVersion.current = 0
    setReport(null)
    setSearchError('')
    setSearchSpent(false)
    setError('')
  }

  function backToUpload() {
    reset({ keepFile: true })
    requestAnimationFrame(() => uploadField.current?.focus())
  }

  function upload(event) {
    event.preventDefault()
    if (!file || !location) return
    run('Preparing your resume…', async () => {
      if (file.size > 5 * 1024 * 1024) throw new Error('Choose a PDF no larger than 5 MB.')
      const form = new FormData()
      form.append('file', file)
      const extracted = await post('/resume/extract', form)
      try {
        await loadPreview(extracted.extracted_text)
      } catch (failure) {
        if (failure.status === 503 && failure.message.startsWith('GLiNER')) setManualSource(extracted.extracted_text)
        throw failure
      }
    })
  }

  async function loadPreview(text, manual = false) {
    const result = await post(endpoint + '/preview', { extracted_text: text, privacy, manual })
    if (privacy === 'hide' && !manual) parsePrivacyFindings(result.findings, text)
    setPreview(result)
    setDraft(manual || privacy === 'keep' ? { text: result.outgoing_text, items: [] }
      : createRecommendationDraft(result.findings, text, result.outgoing_text, true))
    setManualSource(null)
  }

  function outgoing(prepared) {
    const { session_id, version, outgoing_text } = prepared
    return { session_id, version, outgoing_text }
  }

  const searchDisabled = !draft.text.trim() || searchSpent || !!busy ||
    (!preview?.search_token && draft.text === preview?.outgoing_text)

  function search() {
    if (!preview || !draft.text.trim() || searchSpent) return
    return run('Finding matching jobs…', async () => {
      setSearchError('')
      let prepared = preview
      if (draft.text !== preview.outgoing_text || draftVersion.current !== preview.version) {
        prepared = { ...preview, ...await post(endpoint + '/draft', {
          session_id: preview.session_id, version: ++draftVersion.current, outgoing_text: draft.text, privacy,
        }) }
        setPreview(prepared)
      }
      if (!prepared.search_token) return
      setSearchSpent(true)
      try {
        setReport(await post(endpoint + '/search', {
          ...outgoing(prepared), country, location_id: location.id, location_seal: location.seal,
          roles: prepared.roles, roles_seal: prepared.roles_seal, approval_token: prepared.search_token,
          experience_level: prepared.experience_level, search_titles: prepared.search_titles,
        }))
      } catch (failure) {
        const messages = {
          unavailable: 'The job search provider is temporarily unavailable. No automatic retry was made.',
          quota: 'The job search provider reached a rate or credit limit.',
          local_budget: 'The local job search credit budget has been reached.',
        }
        const detail = failure.searchDetail
        const legacyUnavailable = detail === 'The job-search provider could not be reached. No retry was made.'
        setSearchError(messages[legacyUnavailable ? 'unavailable' : detail?.code] ??
          (failure.status === 429 ? failure.message :
            failure.status === 401 ? 'Your sign-in expired. Sign in again to search.' :
            [403, 409, 410].includes(failure.status) ? 'This search approval is no longer valid. Start a new review.' :
              'Novinity could not complete the search. Start a new review to try again.'))
        if (failure.status === 429 && detail === 'Too many resume requests. Try again in a minute.') {
          setSearchSpent(false)
        }
        if (typeof detail?.retry_token === 'string' && detail.retry_token) {
          setPreview({ ...prepared, search_token: detail.retry_token })
          setSearchSpent(false)
        }
      }
    })
  }

  function openRoadmap(event, job) {
    if (job.roadmap.session_id || (demo ? !demoNvidia : roadmapMode === 'disabled')) return
    event.preventDefault()
    return run('Opening roadmap…', async () => {
      const roadmap = demo
        ? await post(endpoint + '/demo-roadmap', { job_id: job.id })
        : await post(endpoint + '/open-roadmap', {
          session_id: preview.session_id, version: preview.version, rank: job.rank,
        })
      setReport((current) => ({
        ...current,
        results: current.results.map((result) => result.id === job.id ? { ...result, roadmap } : result),
      }))
      window.location.hash = roadmapPath + job.rank
    })
  }

  return (
    <>
      {roadmapRank === null && <AIWorkflowBack disabled={!!busy} onBack={preview && !report ? backToUpload : undefined} />}
      <section className="resume-review discovery-workflow" aria-label="Find matching jobs" hidden={roadmapRank !== null}>
        {mode === 'disabled' && <p>Automatic job discovery is currently unavailable.</p>}
        {demo && <p>{demoNvidia
          ? 'Fictional job demo. Matching stays local. The Junior Backend Developer roadmap can use NVIDIA after consent.'
          : 'Fictional job demo. No TheirStack credits or NVIDIA calls are used.'}</p>}
        {mode === 'mock' && <p>Mock mode uses fictional jobs and sends nothing to external providers.</p>}
        {error && <p className="error" role="alert">{resumeUiText(error)}</p>}
        {busy && <p role="status">{busy}</p>}
        {mode !== 'disabled' && !preview && (
          <form className="resume-panel discovery-form" onSubmit={upload}>
            <h2>Upload your resume</h2>
            <label htmlFor="discovery-file">PDF resume (up to 5 MB)</label>
            <input ref={uploadField} id="discovery-file" type="file" accept=".pdf,application/pdf" disabled={!!busy}
              onChange={(event) => { setManualSource(null); setFile(event.target.files[0] || null) }} />
            {file && <p className="resume-selected-file">Selected PDF: {file.name}</p>}
            <ResumePrivacyOptions privacy={privacy} onChange={(value) => { setManualSource(null); setPrivacy(value) }} disabled={!!busy} />
            <h3>Where do you want to work?</h3>
            <label htmlFor="discovery-country">Country</label>
            <select id="discovery-country" value={country} disabled={!!busy} onChange={(event) => {
              setUseDefaultLocation(false)
              setCountry(event.target.value)
              setLocation(null)
            }}>
              <option value="">Select a country</option>
              {(demo ? countries.filter(({ value }) => value === 'JP') : countries).map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
            </select>
            {country && active && <CityRegionPicker key={country} country={country} selected={location}
              onSelect={setLocation} useTokyoDefault={useDefaultLocation && !location}
              request={account.request} disabled={!!busy} mock={mode === 'mock'} demo={demo} />}
            <div className="resume-actions">
              <button disabled={!location || !file || !!busy}>{manualSource === null ? 'Upload and Review' : 'Retry privacy review'}</button>
              {manualSource !== null && <button type="button" disabled={!!busy}
                onClick={() => run('Preparing your resume…', () => loadPreview(manualSource, true))}>Edit manually</button>}
            </div>
          </form>
        )}
        {preview && !report && (
          <div className="resume-panel discovery-search">
            <header>
              <h2 ref={reviewHeading} tabIndex={-1}>Find your next opportunity</h2>
              <p>{demo ? 'Compare fictional junior jobs with your resume.' : 'Discover real jobs tailored to your resume.'}</p>
            </header>
            <section aria-labelledby="discovery-resume-review">
              <h3 id="discovery-resume-review">Review your resume</h3>
              <p>{privacy === 'keep' ? (draft.text === preview.outgoing_text && preview.version === 0
                ? 'Novinity will use the original resume text for job matching. You can edit it before continuing.'
                : 'Novinity will use the edited resume text for job matching.') :
                preview.manual ? 'Automatic review is unavailable. Remove any private details manually.' :
                'Click highlighted text to review it, or edit the draft.'}</p>
              <PrivacyFindings draft={draft} disabled={!!busy} editorId="discovery-resume-draft"
                onEdit={(text) => setDraft((current) => editDraft(current, text))}
                onChoose={(index, replace) => setDraft((current) => choosePrivacyFinding(current, index, replace))} />
              <p>Novinity checks this text locally for skills.{!demo && ' If you generate a roadmap later, you’ll review and approve the data shared with NVIDIA separately.'}</p>
            </section>
            <div className="discovery-search-location">
              <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
                <path d="M20 10c0 5-8 10-8 10S4 15 4 10a8 8 0 1 1 16 0Z" />
                <circle cx="12" cy="10" r="2.5" />
              </svg>
              <div><span>Selected work location</span><strong>{location.label}</strong></div>
            </div>
            {preview.preview_only && <p>Local resume review. Job search and roadmaps are disabled.</p>}
            {!preview.preview_only && !preview.search_token && !searchSpent && draft.text === preview.outgoing_text &&
              <p>Novinity could not find a suitable search title. Edit your resume or go back to review a different one.</p>}
            {searchError && <p className="error discovery-search-error" role="alert">{searchError}</p>}
            <div className="resume-actions">
              {!preview.preview_only && <button disabled={searchDisabled}
                onClick={() => searchDialog.current?.showModal()}>
                {privacy === 'keep' ? 'Confirm and Continue' : 'Find matching jobs'}
              </button>}
              <button className="resume-secondary" disabled={!!busy} onClick={backToUpload}>Back to Upload</button>
            </div>
            {!preview.preview_only && (
              <dialog ref={searchDialog} className="recommendation-confirm-dialog discovery-search-confirm-dialog"
                aria-labelledby="discovery-search-confirm-title" aria-describedby="discovery-search-confirm-message"
                onCancel={(event) => { event.preventDefault(); searchDialog.current?.close() }}>
                <h3 id="discovery-search-confirm-title">Confirm your resume</h3>
                <p id="discovery-search-confirm-message">{privacy === 'keep'
                  ? 'Use your original resume, including personal information, to find matching jobs?'
                  : 'Use your reviewed resume with approved privacy changes to find matching jobs?'}</p>
                <div className="resume-actions">
                  <button type="button" className="resume-secondary" autoFocus onClick={() => searchDialog.current?.close()}>Go Back</button>
                  <button type="button" disabled={searchDisabled} onClick={() => {
                    if (!searchDialog.current?.open) return
                    searchDialog.current.close()
                    search()
                  }}>Confirm &amp; Find Jobs</button>
                </div>
              </dialog>
            )}
          </div>
        )}
        {report && (
          <div className="resume-panel">
            <h2 ref={resultsHeading} tabIndex={-1}>Recommended Jobs</h2>
            {report.retrieved === 0 && <p>{demo ? 'No fictional postings were found.' : 'TheirStack returned no postings for this search.'}</p>}
            {report.retrieved > 0 && !report.results.length && <p>No postings could be recommended for this search. You can still review any links below.</p>}
            {report.excluded > 0 && <p>Listings excluded by safety or duplicate checks: {report.excluded}.</p>}
            <p>Skills mentioned in a resume can help explain a suggestion. Check the posting for full qualifications.</p>
            <ol className="discovery-results">
              {report.results.map((job) => (
                <li className="recommendation-card discovery-result-card" key={job.id}>
                  <header className="discovery-result-header">
                    <h3>#{job.rank} {job.title}</h3>
                    <p className="discovery-result-meta">
                      <span>{job.company}</span>
                      {job.location && <span>{job.location}</span>}
                      <span>{job.posted ? <>Posted <time dateTime={job.posted}>{job.posted}</time></> : 'Posting date unavailable'}</span>
                      <span>{demo || mode === 'mock' ? 'Fictional test posting' : 'TheirStack'}</span>
                    </p>
                  </header>
                  <div className="discovery-result-details">
                    <RecommendationDetails job={job} />
                  </div>
                  <div className="discovery-result-actions">
                    <PostingLink job={job} action />
                    <a className="ai-workflow-back" href={roadmapPath + job.rank} onClick={(event) => openRoadmap(event, job)}
                      aria-label={`View Roadmap for ${job.title}`}>View Roadmap</a>
                  </div>
                </li>
              ))}
            </ol>
            <PostingListings title="More relevant postings" jobs={report.other_postings} />
            <PostingListings title="Other discovered postings" jobs={report.not_assessable.filter(
              (job) => !report.results.some((result) => result.id === job.id))}
              describe={(job) => assessmentBarriers[job.reason]} />
            <div className="resume-actions resume-navigation">
              <button disabled={!!busy} onClick={() => reset()}>Start a new search</button>
            </div>
          </div>
        )}
      </section>
      {report?.results.map((job) => (
        <section key={job.id} className="resume-review" hidden={roadmapRank !== job.rank}>
          <a className="ai-workflow-back" href={resultsPath}>Back to Recommended Jobs</a>
          <div className="resume-panel discovery-roadmap-panel">
            <RoadmapJobHeading job={job} headingRef={roadmapRank === job.rank ? roadmapHeading : undefined} />
            <div className="discovery-result-details">
              <RecommendationDetails job={job} />
            </div>
            {job.qualification_details_limited &&
              <p>This roadmap will offer general preparation ideas because the posting’s technical requirements are unclear.</p>}
            {demo && <p>{demoNvidia && job.roadmap.session_id
              ? 'Fictional roadmap test. Only the previewed fictional data is shared with NVIDIA after consent.'
              : 'This is a fictional posting. The demo generates a local roadmap.'}</p>}
            <CareerRoadmap snapshot={job.roadmap} account={account}
              mode={demo && !(demoNvidia && job.roadmap.session_id) ? 'disabled' : roadmapMode}
              localSkills={job.missing_skills} keywordMatch active={active && roadmapRank === job.rank}
              onStale={() => setError('This roadmap approval is stale. Start a new search if you need a fresh assessment.')}
              onExpired={() => setError('This roadmap session expired. Start a new search to try again.')} />
            {error && roadmapRank === job.rank && <p className="error" role="alert">{resumeUiText(error)}</p>}
          </div>
        </section>
      ))}
      {roadmapRank !== null && !report?.results.some((job) => job.rank === roadmapRank) && (
        <section className="resume-panel">
          <h1 ref={roadmapHeading} tabIndex={-1}>Career Roadmap</h1>
          <p>Open the roadmap from a job in your current recommendations.</p>
          <a className="ai-workflow-back" href={resultsPath}>Back to Recommended Jobs</a>
        </section>
      )}
    </>
  )
}
