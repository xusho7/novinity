import { createElement, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from '../src/App.jsx'
import '../src/styles/index.css'

const variant = document.body.dataset.variant
const usingMockConfig = variant === 'mock'

const rowsByUser = { a: [], b: [] }
const sessionsByEmail = {
  'user-a@example.test': { user: { id: 'a' }, access_token: 'fixture-a' },
  'user-b@example.test': { user: { id: 'b' }, access_token: 'fixture-b' },
}
const subscribers = new Set()
const sessionKey = 'novinity-browser-fixture-session'
function changeSession(session, event) {
  if (session) sessionStorage.setItem(sessionKey, JSON.stringify(session))
  else sessionStorage.removeItem(sessionKey)
  for (const callback of subscribers) callback(event, session)
}
let signupCalls = 0
let googleCalls = 0
let googleStartError = true
let resetRequests = 0
let passwordUpdates = 0
const privateAuthError = { message: 'Private fixture auth error' }
const auth = {
  onAuthStateChange(callback) {
    subscribers.add(callback)
    queueMicrotask(() => {
      if (subscribers.has(callback)) callback('INITIAL_SESSION', JSON.parse(sessionStorage.getItem(sessionKey)))
    })
    return { data: { subscription: { unsubscribe: () => subscribers.delete(callback) } } }
  },
  async signUp({ email }) {
    signupCalls += 1
    if (email === 'failure@example.test') return { error: privateAuthError }
    return { data: { session: null }, error: null }
  },
  async signInWithOAuth({ provider, options }) {
    googleCalls += 1
    expect(provider === 'google' && options.redirectTo === window.location.origin + '/auth/callback',
      'Google OAuth did not use the fixed same-origin callback')
    if (googleStartError) return { error: privateAuthError }
    return { error: null }
  },
  async signInWithPassword({ email }) {
    if (!sessionsByEmail[email]) return { error: privateAuthError }
    changeSession(sessionsByEmail[email], 'SIGNED_IN')
    return { error: null }
  },
  async resetPasswordForEmail(email, { redirectTo }) {
    resetRequests += 1
    expect(redirectTo === window.location.origin + '/reset-password', 'Recovery redirect is incorrect')
    return { error: email === 'failure@example.test' ? privateAuthError : null }
  },
  async updateUser({ password }) {
    expect(password === 'fictional-12', 'Unexpected password reached the mocked provider')
    passwordUpdates += 1
    changeSession(sessionsByEmail['user-a@example.test'], 'USER_UPDATED')
    return { error: null }
  },
  async signOut() {
    changeSession(null, 'SIGNED_OUT')
    return { error: null }
  },
}
let pendingSave
const requests = []
const resume = 'Built a fictional Python tracker.'
const longRecommendationTitle = 'Junior Data Operations Assistant for Internal Reporting, Data Quality, and Workflow Automation'
const longRecommendationReason = 'Has hands-on tracker experience that could support internal reporting, including organizing records, checking for inconsistent entries, and explaining how the tool works to teammates.'
const recommendationSkills = ['Python', 'Data validation', 'Workflow automation', 'Reporting', 'Documentation', 'Record management']
let approvals = 0
let sessions = 0
const failedActions = new Set()
let roadmapFixture = null
const demoRoadmaps = new Map()
let secondDiscoveryRoadmap = null
let controlledDiscovery = false
let roadmapProviderUnavailable = false
let roadmapStoreFull = false
let privacyFindingsUnavailable = false
const searchOutcomes = []
let releaseSearchResponse
let onlyUnassessablePostings = false
window.fetch = async (url, options = {}) => {
  const method = options.method ?? 'GET'
  const body = typeof options.body === 'string' ? JSON.parse(options.body) : null
  const token = new Headers(options.headers).get('Authorization')
  requests.push({ url, method, body, token })
  if (url.startsWith('/applications')) {
    const owner = {'Bearer fixture-a': 'a', 'Bearer fixture-a-refreshed': 'a', 'Bearer fixture-b': 'b'}[token]
    if (!owner) return Response.json({ detail: 'Missing fixture token' }, { status: 401 })
    const rows = rowsByUser[owner]
    if (url === '/applications') {
      if (method === 'GET') return Response.json(rows)
      const row = { ...body, id: 1 }
      if (body.company === 'Delayed fixture') {
        return new Promise((resolve) => {
          pendingSave = { signal: options.signal, complete: () => resolve(Response.json(row, { status: 201 })) }
        })
      }
      rows.push(row)
      return Response.json(row, { status: 201 })
    }
    if (url === '/applications/1' && method === 'PATCH') {
      Object.assign(rows[0], body)
      return Response.json(rows[0])
    }
    if (url === '/applications/1' && method === 'DELETE') {
      rows.pop()
      return new Response(null, { status: 204 })
    }
  }
  if (url.startsWith('/resume/') && !['Bearer fixture-a', 'Bearer fixture-a-refreshed', 'Bearer fixture-b'].includes(token)) {
    return Response.json({ detail: 'Missing fixture token' }, { status: 401 })
  }
  if (url === '/resume/extract') {
    const filename = options.body.get('file').name
    if (filename === 'unreadable-resume.pdf') return Response.json({ detail: 'Résumé has no extractable text' }, { status: 422 })
    if (filename === 'updated-discovery-resume.pdf') return Response.json({ extracted_text: resume + '\nWrote unit tests.\nalex@example.test' })
    return Response.json({ extracted_text: resume + '\nalex@example.test' })
  }
  if (url.includes('/matching/roadmap/')) {
    const fixture = demoRoadmaps.get(body.snapshot_id) ??
      (body.snapshot_id === secondDiscoveryRoadmap?.id ? secondDiscoveryRoadmap : roadmapFixture)
    if (token !== 'Bearer fixture-b' || body.snapshot_id !== fixture?.id) {
      return Response.json({ detail: 'This assessment is no longer available.' }, { status: 409 })
    }
    if (url.endsWith('/prepare')) return Response.json({
      outgoing_text: fixture.outgoing, consent_covered: fixture.covered === true,
    })
    if (url.endsWith('/analyze-covered')) {
      if (!fixture.covered) return Response.json({}, { status: 403 })
      fixture.covered = false
    }
    if (url.endsWith('/approve')) {
      if (body.outgoing_text !== fixture.outgoing) {
        return Response.json({ detail: 'Review the exact preview.' }, { status: 409 })
      }
      return Response.json({ approval_token: `roadmap-token-${++approvals}`, expires_in: 300 })
    }
    if (roadmapProviderUnavailable && url.endsWith('/analyze')) {
      return Response.json({ detail: 'Fixture provider timeout.' }, { status: 504 })
    }
    await new Promise((resolve) => setTimeout(resolve, 120))
    return Response.json({
      projects: [{ title: `${fixture.requirement} sandbox`,
        description: `Build, test, and document a sample using ${fixture.requirement}.`,
        learning_outcome: 'Demonstrate and explain a working example.' },
      ...(fixture === secondDiscoveryRoadmap ? [{ title: 'Query review',
        description: 'Measure a slow SQL query.', learning_outcome: 'Explain the execution plan.' }] : [])],
      skills: [{ name: fixture.requirement, why_useful: 'Practice a skill relevant to the selected position.',
        optional_certification: null }, ...(fixture === secondDiscoveryRoadmap ? [
        { name: 'SQL', why_useful: 'Inspect database queries.', optional_certification: null },
        { name: 'AWS', why_useful: 'Understand cloud deployment options.',
          optional_certification: 'AWS Certified Cloud Practitioner' },
      ] : [])],
    })
  }
  if (url.includes('/discovery/') && url.includes('?demo=true')) {
    expect(token === 'Bearer fixture-b', 'Demo request lacked authentication')
    const [action, query] = url.split('/').at(-1).split('?')
    if (action === 'locations') return Response.json({ locations: [
      { id: 1850147, seal: 'demo-location', label: 'Tokyo, Tokyo, Japan' },
      { id: 1850144, seal: 'demo-prefecture', label: 'Tokyo Prefecture, Japan' },
    ], next_offset: null })
    if (action === 'preview') return Response.json({
      session_id: 'demo-session', version: 0, outgoing_text: body.extracted_text, candidate_limit: 3,
      findings: { original_text: body.extracted_text, detected_items: [] },
      roles: ['software engineer'], roles_seal: 'demo-roles', experience_level: 'early_career',
      search_titles: ['junior software engineer'], title_source: 'local', search_token: 'demo-search',
    })
    if (action === 'demo-roadmap' && variant === 'demo-nvidia') {
      const fixture = demoRoadmaps.get(body.job_id)
      expect(fixture, 'Demo roadmap request did not include a valid fictional job ID')
      return Response.json({ session_id: `session-${fixture.id}`, version: 0, snapshot_id: fixture.id })
    }
    if (action === 'search') {
      expect(body.approval_token === 'demo-search' && body.location_seal === 'demo-location',
        'Demo search used live criteria')
      const results = ['Junior Software Engineer', 'Junior Backend Developer', 'Graduate Software Developer'].map((title, index) => ({
        id: 'demo-' + index, title, rank: index + 1, company: 'Fictional Employer', location: 'Tokyo, Japan',
        url: '', percentage: [100, 50, 0][index], matched_skills: index < 2 ? ['Python'] : [],
        missing_skills: index > 0 ? ['Rust'] : [], roadmap: { snapshot_id: 'demo-' + index },
      }))
      if (variant === 'demo-nvidia') {
        expect(new URLSearchParams(query).get('demo_nvidia') === 'true', 'Fictional NVIDIA scope was not requested')
        const jobs = [
          ['demo-web', 'Fictional Cedar Labs', ['Git', 'JavaScript', 'React'], []],
          ['demo-api', 'Fictional Lantern Systems', ['Python', 'PostgreSQL'], ['Docker', 'Redis']],
          ['demo-platform', 'Fictional Orbit Studio', [], ['Kubernetes', 'Rust']],
        ]
        jobs.forEach(([jobId, company, matched, missing], index) => {
          const job = results[index]
          Object.assign(job, { id: jobId, company, matched_skills: matched, missing_skills: missing,
            roadmap: { snapshot_id: jobId } })
          const skills = missing.length ? missing : matched
          const fixture = { id: `snapshot-${jobId}`, requirement: skills[0], outgoing: JSON.stringify({
            basis: 'skill_keywords', position: job.title, company,
            requirements: skills.map((requirement, index) => ({
              reference: index + 1, requirement, evidence_status: missing.length ? 'not_evidenced' : 'demonstrated',
              constraints: [],
            })),
            ...(missing.length && matched.length ? { demonstrated_context: matched } : {}),
          }) }
          demoRoadmaps.set(jobId, fixture)
          demoRoadmaps.set(fixture.id, fixture)
        })
      }
      return Response.json({ demo: true, results, retrieved: 3, excluded: 0, other_postings: [], not_assessable: [] })
    }
  }
  if (url.includes('/discovery/')) {
    if (token !== 'Bearer fixture-b') return Response.json({ detail: 'Sign in.' }, { status: 401 })
    const job = { id: 'fixture-posting', title: 'Software Engineer', company: 'Fictional Employer', location: 'Tokyo, Japan',
      description: 'Required:\n- Build an activity tracker.\n- Coordinate volunteer schedules.', url: 'https://example.invalid/jobs/100' }
    const action = url.split('/').at(-1)
    if (action === 'locations') {
      await new Promise((resolve) => setTimeout(resolve, 120))
      const { country, name, offset } = body
      if (country === 'US' && name === '' && offset === 0) {
        return Response.json({ detail: 'Invalid job discovery request.' }, { status: 422 })
      }
      if (country === 'DE') {
        const previous = requests.filter((entry) => entry.url === url && entry.body.country === 'DE').length
        if (previous === 1) return Response.json({ detail: 'Provider unavailable' }, { status: 502 })
        return Response.json({
          locations: [{ id: 2950159, seal: 'berlin-seal', label: 'Berlin, Germany' }], next_offset: null,
        })
      }
      if (country === 'BR' && !name) return Response.json({
        locations: [{ id: 3448439, seal: 'brazil-seal', label: 'São Paulo, Brazil' }], next_offset: null,
      })
      if (country === 'JP' && (!name || name.toLowerCase() === 'tokyo')) {
        const city = offset ? { id: 1853909, seal: 'osaka-seal', label: 'Osaka, Japan' }
          : { id: 1850147, seal: 'location-seal', label: 'Tokyo, Japan' }
        const locations = name ? [city, { id: 1850144, seal: 'prefecture-seal', label: 'Tokyo Prefecture, Japan' }] : [city]
        return Response.json({ locations, next_offset: !offset && !name ? 20 : null })
      }
      return Response.json({ locations: [], next_offset: null })
    }
    if (action === 'preview') {
      const original_text = body.extracted_text
      const detected_items = []
      for (const [original_span, category, suggested_action, replacement_text] of [
        ['Python', 'PERSON', 'review', 'Jordan Sampleton'],
        ['alex@example.test', 'EMAIL_ADDRESS', 'replace', 'candidate@example.invalid'],
      ]) {
        const index = original_text.indexOf(original_span)
        if (index >= 0) {
          const start = Array.from(original_text.slice(0, index)).length
          detected_items.push({ original_span, category, suggested_action, replacement_text,
            start, end: start + original_span.length })
        }
      }
      return Response.json({ session_id: 'discovery-session', version: 0,
        outgoing_text: body.privacy === 'keep' ? body.extracted_text : body.extracted_text.replace('alex@example.test', 'candidate@example.invalid'),
        findings: { original_text, detected_items },
        candidate_limit: 4, roles: ['software engineer'], roles_seal: 'roles-seal', search_token: 'search-token',
        experience_level: controlledDiscovery ? 'early_career' : 'unspecified',
        title_source: 'local',
        search_titles: controlledDiscovery ? ['junior software engineer', 'software engineer'] : ['software engineer'] })
    }
    if (action === 'draft') return Response.json({ ...body, roles: ['software engineer'], roles_seal: 'roles-seal',
      search_token: 'search-token', experience_level: 'unspecified', search_titles: ['software engineer'] })
    if (action === 'approve-resume' || action === 'analyze-resume') {
      return Response.json({ detail: 'NVIDIA unavailable in discovery tests.' }, { status: 503 })
    }
    if (action === 'search') {
      const outcome = searchOutcomes.shift()
      if (outcome === 'unavailable') {
        await new Promise((resolve) => { releaseSearchResponse = resolve })
      } else {
        await new Promise((resolve) => setTimeout(resolve, 120))
      }
      if (outcome === 'local_rate_limit') return Response.json({
        detail: 'Too many resume requests. Try again in a minute.',
      }, { status: 429 })
      if (outcome === 'empty') return Response.json({ results: [], retrieved: 0, excluded: 0, other_postings: [], not_assessable: [] })
      if (outcome) return Response.json({ detail: { code: outcome,
        ...(['unavailable', 'quota'].includes(outcome) && { retry_token: 'replacement-' + outcome }),
      } }, { status: 502 })
      const notAssessable = [{ id: 'fixture-public', title: 'Infrastructure Engineer', company: 'Example Infrastructure',
        location: 'Tokyo, Japan', url: 'https://example.invalid/jobs/105', reason: 'insufficient_skills' }]
      const roadmap = (position, skill, index) => {
        const id = 'discovery-snapshot-' + index
        return { id, covered: false, requirement: skill,
          outgoing: JSON.stringify({ basis: 'skill_keywords', position, company: job.company,
            requirements: [{ reference: 1, requirement: skill, evidence_status: 'not_evidenced', constraints: [] }] }) }
      }
      roadmapFixture = roadmap(job.title, 'Git', 1)
      secondDiscoveryRoadmap = roadmap('Backend Engineer (Hybrid - Tokyo)', 'PostgreSQL', 2)
      return Response.json({
        results: onlyUnassessablePostings ? [
          { ...notAssessable[0], rank: 1, qualification_details_limited: true,
            matched_skills: [], missing_skills: [], roadmap: { snapshot_id: 'role-exploration' } },
        ] : [
          { ...job, rank: 1, percentage: 50, matched_skills: ['Python'], missing_skills: ['Git'], preferred_skills: ['Linux'],
            preferred_qualifications: ['Alternative qualifications'], posted: '2026-11-26',
            roadmap: { snapshot_id: roadmapFixture.id } },
          { ...job, id: 'fixture-posting-2', title: 'Backend Engineer (Hybrid - Tokyo)', rank: 2, percentage: 0,
            matched_skills: [], missing_skills: ['PostgreSQL'],
            roadmap: { snapshot_id: secondDiscoveryRoadmap.id } },
        ],
        retrieved: onlyUnassessablePostings ? 1 : 3, excluded: 0, other_postings: [], not_assessable: notAssessable,
      })
    }
    if (action === 'open-roadmap') {
      if (roadmapStoreFull) return Response.json({
        detail: 'Too many active resume reviews. Close a review or try again later.',
      }, { status: 429 })
      const fixture = body.rank === 2 ? secondDiscoveryRoadmap : roadmapFixture
      return Response.json({ session_id: 'discovery-roadmap-' + body.rank, snapshot_id: fixture.id, version: 0 })
    }
    if (action === 'close') return new Response(null, { status: 204 })
  }
  if (url.endsWith('/recommendations/preview')) {
    if (privacyFindingsUnavailable && !body.manual) {
      return Response.json({ detail: 'GLiNER is unavailable. Retry the review or edit your resume manually.' }, { status: 503 })
    }
    const original_text = body.extracted_text
    const detected_items = [
      ['Python', 'PERSON', 'review', 'Jordan Sampleton'],
      ['alex@example.test', 'EMAIL_ADDRESS', 'replace', 'candidate@example.invalid'],
    ].map(([original_span, category, suggested_action, replacement_text]) => {
      const start = Array.from(original_text.slice(0, original_text.indexOf(original_span))).length
      return { original_span, category, suggested_action, replacement_text, start, end: start + original_span.length }
    })
    const hide = body.privacy === 'hide' && !body.manual
    return Response.json({
      session_id: `recommendations-${++sessions}`, version: 0,
      outgoing_text: hide ? original_text.replace('alex@example.test', 'candidate@example.invalid') : original_text,
      findings: body.manual ? null : { original_text, detected_items },
    })
  }
  if (url.endsWith('/recommendations/draft')) return new Response(null, { status: 204 })
  if (url.endsWith('/recommendations/approve')) {
    return Response.json({ approval_token: `token-${++approvals}`, expires_in: 300 })
  }
  if (url.endsWith('/recommendations/analyze')) {
    if (token !== 'Bearer fixture-b') return Response.json({ detail: 'Missing fixture sign-in' }, { status: 401 })
    await new Promise((resolve) => setTimeout(resolve, 120))
    if (!failedActions.has(url)) {
      failedActions.add(url)
      return Response.json({ detail: 'Private mock response' }, { status: 504 })
    }
  }
  if (url.endsWith('/analyze')) return Response.json({
    recommendations: [{
      title: longRecommendationTitle,
      reasons: [{ reason: 'Built a tracker.', evidence: resume },
        { reason: longRecommendationReason, evidence: 'Python tracker.' }],
      matching_skills: recommendationSkills.map((skill) => ({ skill, evidence: resume })),
      limitations: ['Production deployment is not evidenced.', 'Professional experience in reporting is not established.'],
      skills_to_develop: ['Practice deploying a small application.'],
    }, {
      title: 'Junior Python Developer',
      reasons: [{ reason: 'Used Python to build a tracker.', evidence: resume }],
      matching_skills: [{ skill: 'Python', evidence: resume }],
      limitations: [],
      skills_to_develop: [],
    }, {
      title: 'Technical Support Assistant',
      reasons: [{ reason: 'Built a tool to organize records.', evidence: resume }],
      matching_skills: [{ skill: 'Python', evidence: resume }],
      limitations: [],
      skills_to_develop: [],
    }],
  })
  throw new Error(`Unexpected test request: ${method} ${url}`)
}

function expect(condition, message) {
  if (!condition) throw new Error(message)
}

async function until(check, message) {
  for (let attempt = 0; attempt < 150; attempt++) {
    if (check()) return
    await new Promise((resolve) => setTimeout(resolve, 20))
  }
  throw new Error(message)
}

const select = (selector) => document.querySelector(selector)
const visible = (element) => Boolean(element && !element.closest('[hidden]'))
const button = (label) => [...document.querySelectorAll('button')]
  .find((element) => element.textContent.trim() === label && visible(element))
function confirmHideSearch({ doubleClick = false } = {}) {
  button('Find matching jobs').click()
  const dialog = select('.discovery-search-confirm-dialog[open]')
  expect(dialog, 'Hide search did not open confirmation')
  const confirm = [...dialog.querySelectorAll('button')].find((item) => item.textContent === 'Confirm & Find Jobs')
  confirm.click()
  if (doubleClick) confirm.click()
}
const heading = () => select('main > div:not([hidden]) > h1, main > div:not([hidden]) > .application-auth > h1')?.textContent
const counts = () => requests.filter(({ url }) => url.endsWith('/analyze')).length

function fill(selector, value) {
  const element = select(selector)
  const prototype = Object.getPrototypeOf(element)
  Object.getOwnPropertyDescriptor(prototype, 'value').set.call(element, value)
  element.dispatchEvent(new Event(element.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
}

async function navigate(id, label) {
  select(`a[href="#/${id}"]`).click()
  await until(() => heading() === label, `Did not navigate to ${label}`)
}

function choosePdf(input, filename) {
  const transfer = new DataTransfer()
  transfer.items.add(new File(['fictional'], filename, { type: 'application/pdf' }))
  input.files = transfer.files
  input.dispatchEvent(new Event('change', { bubbles: true }))
}

const visibleResult = () => [...document.querySelectorAll('.resume-analysis-results')].find(visible)

async function run() {
  const mount = () => {
    const root = createRoot(select('#root'))
    root.render(createElement(StrictMode, null, createElement(App, { applicationAuth: auth })))
    return root
  }
  // A normal session must never authorize a password change on an invalid callback.
  history.replaceState(null, '', '/reset-password?error_code=otp_expired')
  changeSession(sessionsByEmail['user-a@example.test'], 'SIGNED_IN')
  let root = mount()
  await until(() => select('[role="alert"]')?.textContent.includes('invalid, expired, or already used'),
    'Invalid recovery link did not show a safe error')
  expect(!button('Update password') && requests.length === 0, 'Invalid link used the restored login session')
  button('Request a new link').click()
  await until(() => button('Send reset link'), 'Recovery retry did not open the request form')
  fill('.application-auth [name="email"]', 'failure@example.test')
  button('Send reset link').click()
  const recoveryMessage = 'If an account exists for that email'
  await until(() => select('.application-auth [role="status"]')?.textContent.includes(recoveryMessage),
    'Recovery did not show a generic response to provider failure')
  expect(resetRequests === 1 && !select('.application-auth').textContent.includes(privateAuthError.message),
    'Recovery request exposed provider details')
  button('Back to Log In').click()
  await until(() => button('Log In'), 'Sign-in did not load')
  select('.application-auth a').click()
  await until(() => button('Send reset link'), 'Forgot password link did not open the request form')
  fill('.application-auth [name="email"]', 'user-a@example.test')
  button('Send reset link').click()
  await until(() => resetRequests === 2 &&
    select('.application-auth [role="status"]')?.textContent.includes(recoveryMessage),
  'Recovery success did not display the same generic response')

  changeSession(sessionsByEmail['user-a@example.test'], 'PASSWORD_RECOVERY')
  await until(() => button('Update password'), 'Valid recovery did not open the reset form')
  expect(requests.length === 0, 'Recovery session loaded Applications')
  root.unmount()
  localStorage.removeItem('novinity-password-recovery')
  localStorage.setItem('careerforge-password-recovery', '1')
  history.replaceState(null, '', '/#/applications')
  root = mount()
  await until(() => button('Request a new link'), 'Restored recovery session bypassed the recovery screen')
  expect(!button('Update password') && requests.length === 0 &&
    localStorage.getItem('novinity-password-recovery') === '1' && !localStorage.getItem('careerforge-password-recovery'),
    'A restored recovery marker should migrate without enabling reset or Applications')
  changeSession(sessionsByEmail['user-a@example.test'], 'PASSWORD_RECOVERY')
  await until(() => button('Update password'), 'Fresh recovery event did not reopen reset')
  fill('[name="password"]', '12345678901')
  fill('[name="confirmation"]', '12345678901')
  button('Update password').click()
  await until(() => select('[role="alert"]')?.textContent.includes('at least 12 characters'),
    'Reset accepted a short password')
  fill('[name="password"]', 'fictional-12')
  fill('[name="confirmation"]', 'different-12')
  button('Update password').click()
  await until(() => select('[role="alert"]')?.textContent.includes('must match'),
    'Reset accepted mismatched passwords')
  expect(passwordUpdates === 0, 'Invalid reset submission reached Supabase')

  fill('[name="confirmation"]', 'fictional-12')
  button('Update password').click()
  await until(() => button('Log In'), 'Reset did not return to login')
  expect(passwordUpdates === 1 && !sessionStorage.getItem(sessionKey) && !select('[name="confirmation"]'),
    'Reset did not clear recovery session and form')
  expect(select('.application-auth [role="status"]')?.textContent.includes('Password updated'),
    'Reset did not confirm success')
  await until(() => button('Log In'), 'Sign-in did not load')
  async function go(path, title) {
    window.location.hash = path
    await until(() => heading() === title, `Did not open ${title}`)
  }

  await go('#/', 'New Opportunities. Infinite Possibilities.')
  expect(select('a[href="#/login"]') && select('a[href="#/signup"]'), 'Homepage auth navigation is missing')
  expect(document.documentElement.scrollWidth === document.documentElement.clientWidth, 'Homepage overflows the viewport')
  const themeRoot = getComputedStyle(document.documentElement)
  const themeColors = {
    primary: '#7952D9', accent: '#4776FF', text: '#17152E',
    canvas: '#F7F8FF', selection: '#EDE8FF', surface: '#FFFFFF',
  }
  for (const [name, hex] of Object.entries(themeColors)) {
    expect(themeRoot.getPropertyValue('--nv-' + name).trim().toUpperCase() === hex, 'Unexpected Novinity ' + name + ' token')
  }
  expect(themeRoot.backgroundColor === 'rgb(247, 248, 255)' &&
    getComputedStyle(select('.home .home-primary')).backgroundColor === 'rgb(121, 82, 217)',
  'Home should use Starlight and Cosmic Purple')

  expect(select('.brand')?.textContent === 'Novinity' &&
    select('.brand')?.getAttribute('aria-label') === 'Novinity home', 'Header branding should identify Novinity')
  const heroHeading = select('.home h1')
  const tagline = select('.home-tagline')
  expect(tagline?.textContent === 'Find Your Nova.' &&
    tagline.getBoundingClientRect().top >= heroHeading.getBoundingClientRect().bottom &&
    getComputedStyle(tagline).textAlign === 'center' && getComputedStyle(heroHeading).textAlign === 'center',
  'Homepage headline and tagline should be centered on separate lines')
  select('.home a[href="#/guest"]').click()
  await until(() => heading() === 'Guest Mode', 'Guest link did not open the tracker')
  const guestPreview = () => select('.guest-assistant')
  expect(guestPreview()?.textContent.includes('Account required') &&
    guestPreview().textContent.includes('AI Job Recommendations') &&
    guestPreview().textContent.includes('AI Job Matching & Career Roadmap') &&
    !guestPreview().textContent.includes('Job Comparison'), 'Guest feature preview is incomplete')
  expect(guestPreview().querySelector('[aria-hidden="true"] svg') &&
    !guestPreview().querySelector('input, button, a[href^="#/ai-career-assistant"]') &&
    !select('.resume-review'), 'Guest preview exposed an AI control')
  expect(document.documentElement.scrollWidth === document.documentElement.clientWidth, 'Guest preview overflows the viewport')
  const guestForm = '#add-application-heading + form'
  function addGuest(company) {
    fill(guestForm + ' [name="company"]', company)
    fill(guestForm + ' [name="position"]', 'Sample role')
    fill(guestForm + ' [name="status"]', 'applied')
    button('Add application').click()
  }
  addGuest('Guest sample')
  await until(() => select('tbody')?.textContent.includes('Guest sample'), 'Guest add did not update the table')
  button('Edit').click()
  await until(() => select('tbody input[name="position"]'), 'Guest edit did not open')
  fill('tbody input[name="position"]', 'Updated guest role')
  button('Save').click()
  await until(() => select('tbody')?.textContent.includes('Updated guest role'), 'Guest edit did not save')
  button('Delete').click()
  await until(() => select('dialog')?.open, 'Guest delete confirmation did not open')
  button('Confirm Delete').click()
  await until(() => !select('tbody'), 'Guest delete did not update the table')

  addGuest('Refresh sample')
  await until(() => select('tbody')?.textContent.includes('Refresh sample'), 'Guest add before remount failed')
  root.unmount()
  root = mount()
  await until(() => heading() === 'Guest Mode' && !select('tbody'), 'Guest records survived a refresh-style remount')
  addGuest('Exit sample')
  await until(() => select('tbody')?.textContent.includes('Exit sample'), 'Guest add before exit failed')
  await go('#/ai-career-assistant/resume-analysis', 'AI Career Assistant')
  expect(!button('Upload PDF') && !button('Generate AI Job Recommendations'), 'Guest could open the AI workflow')
  await go('#/ai-career-assistant/job-comparison', 'AI Career Assistant')
  await until(() => location.hash === '#/ai-career-assistant', 'Guest legacy link did not redirect')
  expect(!select('.resume-review'), 'Guest legacy link opened a resume workflow')
  await go('#/guest', 'Guest Mode')
  expect(!select('tbody'), 'Guest records survived leaving Guest Mode')
  guestPreview().querySelector('a[href="#/login"]').click()
  await until(() => button('Log In'), 'Guest preview Log In did not open Log In')
  await go('#/guest', 'Guest Mode')
  guestPreview().querySelector('a[href="#/signup"]').click()
  await until(() => button('Create Account'), 'Guest preview Sign Up did not open Sign Up')
  expect(!requests.some(({ url }) => url.startsWith('/resume')), 'Guest triggered a resume or AI request')
  await go('#/applications', 'Log In')
  expect(!button('Add application'), 'Guest could open saved applications directly')
  await go('#/', 'New Opportunities. Infinite Possibilities.')
  select('.home a[href="#/signup"]').click()
  await until(() => button('Create Account'), 'Homepage Create Free Account did not open Sign Up')
  select('.page-nav a[href="#/login"]').click()
  await until(() => button('Log In'), 'Homepage Log In did not open Log In')
  expect(!button('Add application') && requests.length === 0, 'Signed-out users must not load applications')
  const authEmail = '.application-auth [name="email"]'
  const authPassword = '.application-auth [name="password"]'
  const authText = () => select('.application-auth').textContent
  expect(button('Continue with Google') && !button('Create Account'), 'Login OAuth option was missing')
  const card = select('.application-auth')
  const googleControl = button('Continue with Google')
  const emailControl = select(authEmail)
  const bounds = card.getBoundingClientRect()
  expect(getComputedStyle(card).backgroundColor === 'rgb(255, 255, 255)' &&
    getComputedStyle(button('Log In')).backgroundColor === 'rgb(121, 82, 217)',
  'Auth card and submit button should use the shared theme')

  expect(Math.abs(bounds.left + bounds.width / 2 - document.documentElement.clientWidth / 2) < 2 &&
    Math.abs(googleControl.getBoundingClientRect().width - emailControl.getBoundingClientRect().width) < 2 &&
    googleControl.getBoundingClientRect().bottom < emailControl.getBoundingClientRect().top &&
    googleControl.querySelectorAll('svg path').length === 4 &&
    card.querySelector('.application-auth-divider').textContent === 'or continue with email',
  'Auth card alignment, Google mark or email divider was incorrect')
  googleControl.focus()
  expect(document.activeElement === googleControl && getComputedStyle(googleControl).outlineStyle !== 'none',
    'Google sign-in lacks a visible focus state')

  button('Sign Up').click()
  await until(() => button('Create Account'), 'Signup view did not open')
  expect(button('Continue with Google') && !button('Log In') && authText().includes('Password must contain at least 12 characters.'), 'Signup password rule was missing')
  fill(authEmail, 'failure@example.test')
  fill(authPassword, '12345678901')
  button('Create Account').click()
  await until(() => select('#signup-password-error'), 'Short signup password did not show an inline error')
  expect(signupCalls === 0, 'Short password reached Supabase')
  fill(authPassword, 'fictional-12')
  button('Create Account').click()
  await until(() => authText().includes('Could not sign up'), 'Signup failure did not show safe guidance')
  expect(!authText().includes(privateAuthError.message), 'Signup exposed the raw error')
  fill(authEmail, 'user-a@example.test')
  button('Create Account').click()
  await until(() => authText().includes('Check your email for a confirmation link'), 'Signup did not show confirmation guidance')
  expect(signupCalls === 2, 'Exactly 12 characters should pass signup validation')
  button('Back to Log In').click()
  await until(() => button('Log In'), 'Login view did not reopen')
  expect(!authText().includes('Check your email for a confirmation link'), 'Signup confirmation persisted on the login view')
  fill(authEmail, 'failure@example.test')
  fill(authPassword, 'short')
  button('Log In').click()
  await until(() => authText().includes('Could not log in'), 'Login failure did not show safe guidance')
  expect(!authText().includes(privateAuthError.message), 'Login exposed the raw error')
  fill(authEmail, 'user-a@example.test')
  button('Log In').click()
  await until(() => button('Add application') && !button('Add application').disabled, 'Applications did not load')
  expect(requests[0].token === 'Bearer fixture-a', 'Restored access token was not sent on GET')
  root.unmount()
  root = mount()
  await until(() => button('Add application') && !button('Add application').disabled, 'Stored session did not restore on remount')
  changeSession({ ...sessionsByEmail['user-a@example.test'], access_token: 'fixture-a-refreshed' }, 'TOKEN_REFRESHED')
  expect(!visible(select('.assistant-choices')), 'Assistant should start hidden')
  fill('#add-application-heading + form [name="company"]', 'Fictional Clinic')
  fill('#add-application-heading + form [name="position"]', 'Coordinator')
  fill('#add-application-heading + form [name="status"]', 'applied')
  button('Add application').click()
  await until(() => select('tbody')?.textContent.includes('Fictional Clinic'), 'Add did not update the table')
  await navigate('ai-career-assistant', 'AI Career Assistant')
  expect(!visible(select('#add-application-heading')), 'Applications should be hidden on assistant page')
  history.back()
  await until(() => select('a[aria-current="page"]').textContent === 'Applications', 'Browser Back did not return to Applications')
  expect(select('tbody').textContent.includes('Coordinator'), 'Navigation lost the application')
  button('Edit').click()
  await until(() => select('tbody input[name="position"]'), 'Edit controls did not open')
  fill('tbody input[name="position"]', 'Program Coordinator')
  button('Save').click()
  await until(() => select('tbody').textContent.includes('Program Coordinator'), 'Edit did not update the table')
  expect(requests.some(({ method, body }) => method === 'PATCH' && body.position === 'Program Coordinator'), 'Edit request was missing')
  button('Delete').click()
  await until(() => select('dialog').open, 'Delete confirmation did not open')
  button('Cancel').click()
  await until(() => !select('dialog').open, 'Cancel did not close the confirmation')
  expect(!requests.some(({ method }) => method === 'DELETE'), 'Cancel sent a delete')
  button('Delete').click()
  await until(() => select('dialog').open, 'Delete confirmation did not reopen')
  button('Confirm Delete').click()
  await until(() => !select('tbody'), 'Delete did not remove the application')
  expect(requests.filter(({ method }) => method !== 'GET').every(({ token }) => token === 'Bearer fixture-a-refreshed'),
    'CRUD writes did not use the refreshed access token')

  const companyInput = '#add-application-heading + form [name="company"]'
  fill(companyInput, 'Delayed fixture')
  fill('#add-application-heading + form [name="position"]', 'Coordinator')
  fill('#add-application-heading + form [name="status"]', 'applied')
  button('Add application').click()
  await until(() => pendingSave, 'Save did not start')
  changeSession(sessionsByEmail['user-b@example.test'], 'SIGNED_IN')
  await until(() => pendingSave.signal.aborted && button('Add application') && !button('Add application').disabled,
    'Account switch did not abort the save and load the new account')
  pendingSave.complete()
  await new Promise((resolve) => setTimeout(resolve, 20))
  expect(select(companyInput).value === '' && !select('tbody') &&
    requests.at(-1).token === 'Bearer fixture-b', 'Previous account state leaked into the new account')
  button('Log out').click()
  await until(() => button('Log In') && !button('Add application'), 'Log out did not clear the tracker')
  expect(!sessionStorage.getItem(sessionKey), 'Fixture session remained after logout')

  changeSession(sessionsByEmail['user-b@example.test'], 'SIGNED_IN')
  await until(() => button('Add application'), 'Signed-in tracker did not reopen')
  const assistant = 'ai-career-assistant'
  const analysis = assistant + '/resume-analysis'
  const comparison = assistant + '/job-comparison'
  const matching = assistant + '/job-matching'
  const discovery = matching + '/discover'
  const analysisAction = 'Generate AI Job Recommendations'
  function workflowBack() {
    const scope = featurePage()
    const controls = scope.querySelectorAll('.ai-workflow-navigation .ai-workflow-back')
    const [control] = controls
    const navigation = scope.querySelector('.ai-workflow-navigation')
    expect(controls.length === 1 && control.textContent.trim() === 'Back' &&
      navigation.previousElementSibling.tagName === 'H1' && navigation.nextElementSibling &&
      control.getBoundingClientRect().height >= 44,
      'One accessible Back control should appear directly below the AI title')
    return control
  }
  async function backToFeatures() {
    const link = workflowBack()
    link.focus()
    expect(document.activeElement === link && getComputedStyle(link).outlineStyle === 'solid',
      'Back should have visible keyboard focus')
    const requestCount = requests.length
    link.click()
    await until(() => heading() === 'AI Career Assistant', 'Back did not open the chooser')
    expect(requests.length === requestCount, 'Returning to the chooser sent an API request')
  }
  function expectNoModalBack() {
    expect(!select('dialog[open] .ai-workflow-back'), 'Consent should use its existing Cancel action')
  }
  const featurePage = () => select('main > .assistant-feature:not([hidden])')
  await navigate(assistant, 'AI Career Assistant')
  const cards = [...select('.assistant-choices').querySelectorAll('a')]
  expect(cards.map((link) => document.getElementById(link.getAttribute('aria-labelledby')).textContent).join('|')
    === 'AI Job Recommendations|AI Job Matching & Career Roadmap', 'Assistant must retain both existing feature links')
  expect(cards[1].getAttribute('href') === `#/${discovery}` &&
    cards[1].textContent.includes('mandatory requirements') &&
    cards[1].textContent.includes('personalized career roadmap') && !select(`a[href="#/${comparison}"]`),
  'Matching card should open job discovery')
  const [first, second] = cards.map((card) => card.getBoundingClientRect())
  expect(Math.abs(first.width - second.width) < 1, 'Feature cards should have equal widths')
  if (matchMedia('(max-width: 40rem)').matches) {
    expect(first.left === second.left && first.bottom < second.top, 'Mobile feature cards should stack')
    expect(document.documentElement.scrollWidth === document.documentElement.clientWidth, 'Mobile chooser should not overflow')
  } else {
    expect(first.top === second.top && first.right < second.left, 'Desktop feature cards should be side by side')
    expect(first.height === second.height, 'Desktop feature cards should have equal heights')
  }
  const comingSoon = select('.assistant-coming-soon')
  const placeholder = comingSoon.getBoundingClientRect()
  const label = comingSoon.querySelector('.assistant-coming-soon-label')
  const chooserCenter = (first.left + second.right) / 2
  expect(comingSoon.querySelector('h2').textContent === 'AI Job Fairs & Events' &&
    comingSoon.querySelector('p').textContent === 'Discover job fairs, career events, and networking opportunities near you.' &&
    label.textContent === 'Coming Soon' && label.getBoundingClientRect().left > placeholder.left + placeholder.width / 2 &&
    Math.abs(placeholder.width - first.width) < 1 &&
    Math.abs((placeholder.left + placeholder.right) / 2 - chooserCenter) < 1 &&
    placeholder.top > Math.max(first.bottom, second.bottom),
    'The static event card should be centered below both links at their width, with a visible upper-right label')
  if (!matchMedia('(max-width: 40rem)').matches) {
    expect(placeholder.height === first.height && placeholder.height === second.height,
      'All three feature cards should have identical heights on wider viewports')
  }
  const initialHash = location.hash
  const initialRequests = requests.length
  cards[1].focus()
  comingSoon.focus()
  expect(!comingSoon.matches('[tabindex], [role="button"], [role="link"]') &&
    !comingSoon.querySelector('a, button, input, [tabindex]') && document.activeElement === cards[1],
    'The Coming Soon card must stay out of the keyboard tab order')
  comingSoon.click()
  comingSoon.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
  comingSoon.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }))
  expect(location.hash === initialHash && requests.length === initialRequests,
    'The Coming Soon card must not navigate or send requests')
  for (const card of cards) {
    card.focus()
    const style = getComputedStyle(card)
    expect(document.activeElement === card && style.outlineStyle === 'solid', 'Feature link should have visible keyboard focus')
    card.click()
    const title = document.getElementById(card.getAttribute('aria-labelledby')).textContent
    await until(() => heading() === title, `Card did not open ${title}`)
    await backToFeatures()
    card.click()
    await until(() => heading() === title, `Card did not reopen ${title}`)
    history.back()
    await until(() => heading() === 'AI Career Assistant', 'Browser Back did not return to the chooser')
  }
  expect(!visible(select('#resume-analysis-file')) && !visible(select('#job-description-heading')),
    'A workflow appeared on the landing page')

  await navigate(analysis, 'AI Job Recommendations')
  expect(visible(select('#resume-analysis-file')) && !visible(select('#job-description-heading')),
    'Analysis displayed the comparison workflow')
  expect(!visibleResult(), 'Analysis displayed results before completion')
  const recommendationFile = select('#resume-analysis-file')
  const privacyCards = [...recommendationFile.form.querySelectorAll('.recommendation-privacy-card')]
  const [hideCard, keepCard] = privacyCards
  const hideRadio = hideCard.querySelector('input[type=radio]')
  const keepRadio = keepCard.querySelector('input[type=radio]')
  expect(privacyCards.length === 2 && hideRadio.checked && !keepRadio.checked &&
    hideRadio.name === keepRadio.name && hideCard.closest('fieldset').querySelector('legend').textContent === 'Personal information' &&
    hideCard.textContent.includes('Recommended'), 'Privacy cards should be a native radio group with Hide selected by default')
  hideRadio.focus()
  expect(document.activeElement === hideRadio && getComputedStyle(hideCard).outlineStyle === 'solid' &&
    getComputedStyle(hideCard).borderColor !== getComputedStyle(keepCard).borderColor,
    'Privacy cards should show keyboard focus and selection')
  const [hideBox, keepBox] = privacyCards.map((card) => card.getBoundingClientRect())
  expect(matchMedia('(max-width: 40rem)').matches
    ? hideBox.bottom <= keepBox.top
    : hideBox.top === keepBox.top && hideBox.right < keepBox.left,
  'Privacy cards should stack on mobile and sit side by side on desktop')
  choosePdf(recommendationFile, 'unreadable-resume.pdf')
  button('Upload and Review').click()
  await until(() => select('[role="alert"]')?.textContent.includes('Resume has no extractable text'),
    'Unreadable resume did not show a recoverable error')
  expect(!button(analysisAction), 'Unreadable resume enabled generation')
  choosePdf(recommendationFile, 'resume-analysis.pdf')
  button('Upload and Review').click()
  await until(() => button(analysisAction), 'Recommendation preview did not open')
  const review = select('[aria-labelledby="recommendation-outgoing-heading"]')
  const outgoingReview = review.querySelector('[aria-label="Exact resume text"]')
  const editResume = (field, value) => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(field, value)
    field.dispatchEvent(new Event('input', { bubbles: true }))
  }
  expect(outgoingReview.textContent === resume + '\ncandidate@example.invalid',
    'Default privacy mode did not start with the synthetic replacement')
  const uncertain = outgoingReview.querySelectorAll('button[title="Review"]')
  expect(uncertain.length === 1 && uncertain[0].textContent === 'Python' &&
    !review.textContent.includes('alex@example.test') && !review.querySelector('details, ul, textarea') &&
    !requests.some(({ url }) => url.endsWith('/recommendations/approve') || url.endsWith('/recommendations/analyze')),
    'Only unresolved text should be highlighted in the protected preview')
  expect(!featurePage().querySelector('.resume-privacy-note') &&
    document.documentElement.scrollWidth === document.documentElement.clientWidth, 'Privacy warning boxes should be removed and the review should fit the viewport')
  uncertain[0].click()
  await until(() => button('Replace'), 'Clicking a highlight should open a single review control')
  button('Replace').click()
  await until(() => outgoingReview.textContent.includes('Jordan Sampleton'), 'Replace must change the selected portion of the draft')
  expect(!outgoingReview.querySelector('[title="Review"]'), 'A replaced finding remained highlighted')
  const requestsBeforeBack = requests.length
  workflowBack().click()
  await until(() => visible(select('#resume-analysis-file')), 'Recommendation Back did not reopen upload')
  expect(!button('Upload and Review').disabled && select('#resume-analysis-file').form.textContent.includes('resume-analysis.pdf'),
    'Recommendation Back lost the selected PDF')
  expect(requests.slice(requestsBeforeBack).every(({ url }) => url.endsWith('/close')), 'Back submitted the resume')
  privacyFindingsUnavailable = true
  button('Upload and Review').click()
  await until(() => button('Edit manually'), 'Unavailable GLiNER did not offer manual editing')
  expect(button('Retry privacy review') && !button(analysisAction), 'GLiNER failure must not silently open a draft')
  button('Edit manually').click()
  await until(() => button(analysisAction), 'Explicit manual editing did not open')
  expect(select('[aria-label="Exact resume text"]').textContent === resume + '\nalex@example.test',
    'Manual editing must start with the original text')
  privacyFindingsUnavailable = false
  const beforeConsent = () => requests.filter(({ url }) => /\/recommendations\/(approve|analyze)$/.test(url)).length
  const requestsBeforeConsent = counts()
  const approvalsBeforeConsent = beforeConsent()
  expect(!select('dialog.recommendation-confirm-dialog'), 'Confirmation appeared before Generate')
  button(analysisAction).click()
  await until(() => select('dialog.recommendation-confirm-dialog[open]'), 'Generate did not open the modal')
  const dialogBounds = select('dialog.recommendation-confirm-dialog').getBoundingClientRect()
  expect(dialogBounds.left >= 0 && dialogBounds.right <= document.documentElement.clientWidth &&
    dialogBounds.top >= 0 && dialogBounds.bottom <= document.documentElement.clientHeight,
    'Confirmation exceeds the viewport')
  expect(!select('dialog[open] pre') && select('[aria-label="Exact resume text"]'),
    'Confirmation should leave the exact draft in the review without duplicating it')
  expectNoModalBack()
  const recommendationDialog = select('dialog.recommendation-resume-confirm-dialog[open]')
  expect(recommendationDialog.querySelector('h3').textContent === 'Confirm your resume' &&
    recommendationDialog.textContent.includes('Use your reviewed resume with approved privacy changes to generate job recommendations?') &&
    recommendationDialog.textContent.includes('NVIDIA will receive your reviewed resume text') &&
    document.activeElement === button('Go Back'), 'Hide consent should explain sharing and focus Go Back')
  recommendationDialog.dispatchEvent(new Event('cancel', { cancelable: true }))
  await until(() => !select('dialog.recommendation-confirm-dialog'), 'Escape did not dismiss confirmation')
  expect(document.activeElement === button(analysisAction), 'Escape did not restore focus to Generate')
  button(analysisAction).click()
  await until(() => select('dialog.recommendation-resume-confirm-dialog[open]'), 'Confirmation did not reopen')
  button('Go Back').click()
  await until(() => !select('dialog.recommendation-confirm-dialog'), 'Go Back did not dismiss confirmation')
  expect(beforeConsent() === approvalsBeforeConsent && counts() === requestsBeforeConsent,
    'Opening or cancelling confirmation reached approval or inference')
  button('Edit resume').click()
  await until(() => select('#recommendation-resume-draft'), 'Manual editor did not open')
  editResume(select('#recommendation-resume-draft'), 'Discard this draft.')
  expect(!featurePage().querySelector('.resume-privacy-note'), 'Editing should not show a warning box')
  button('Back to Upload').click()
  await until(() => visible(select('#resume-analysis-file')), 'Back did not return to upload')
  const newFile = select('#resume-analysis-file')
  const privacyChoices = newFile.form.querySelector('fieldset')
  expect(newFile.compareDocumentPosition(privacyChoices) & Node.DOCUMENT_POSITION_FOLLOWING,
    'Privacy choices should follow the PDF field')
  expect(privacyChoices.compareDocumentPosition(button('Upload and Review')) & Node.DOCUMENT_POSITION_FOLLOWING,
    'Privacy choices should precede the review button')
  privacyChoices.querySelectorAll('.recommendation-privacy-card')[1].click()
  expect(privacyChoices.querySelector('input[value="keep"]').checked &&
    !privacyChoices.querySelector('input[value="hide"]').checked, 'Clicking the Keep card should change the native selection')
  choosePdf(newFile, 'resume-analysis.pdf')
  button('Upload and Review').click()
  await until(() => button(analysisAction), 'Keep mode preview did not open')
  const kept = select('[aria-labelledby="recommendation-outgoing-heading"]')
  expect(kept.querySelector('[aria-label="Exact resume text"]').textContent === resume + '\nalex@example.test' &&
    !kept.querySelector('.resume-review-highlight') && !button('Keep') && !button('Replace'),
    'Keep mode must display the original text without detector controls')
  button('Edit resume').click()
  await until(() => kept.querySelector('textarea'), 'Keep-mode editor did not open')
  const keptDraft = kept.querySelector('textarea')
  expect(keptDraft.value === resume + '\nalex@example.test' &&
    !kept.querySelector('.resume-privacy-note'), 'Keep mode did not regenerate from the original resume')
  editResume(keptDraft, '')
  expect(button(analysisAction).disabled, 'A blank edited draft should not open consent')
  const editedResume = resume + '\nAdded a local test.\n'
  editResume(keptDraft, editedResume)
  async function confirmRecommendations() {
    const priorProviderCalls = beforeConsent()
    button(analysisAction).click()
    await until(() => button('Confirm and Generate Recommendations'), 'Fresh approval was not available')
    expect(select('dialog.recommendation-resume-confirm-dialog[open]').textContent.includes(
      'Use your original resume, including personal information, to generate job recommendations?') &&
      !select('dialog[open] pre') &&
      requests.findLast(({ url }) => url.endsWith('/recommendations/draft')).body.outgoing_text === editedResume &&
      beforeConsent() === priorProviderCalls, 'Edited preview should bind exact text locally before approval')
    const approve = button('Confirm and Generate Recommendations')
    approve.click()
    approve.click()
    await until(() => featurePage().querySelector('[role="status"]'), 'Recommendation loading did not appear')
    expect(workflowBack().disabled, 'Back should be disabled while recommendations are processing')
  }
  await confirmRecommendations()
  await until(() => select('[role="alert"]')?.textContent.includes('did not respond in time'),
    'Recommendation failure did not show safe guidance')
  expect(counts() === requestsBeforeConsent + 1 && !button('Confirm and Generate Recommendations'), 'Duplicate request or stale approval after failure')
  await confirmRecommendations()
  await until(() => visibleResult()?.textContent.includes('Python'), 'Analysis result did not render')
  expect(location.hash === `#/${analysis}/results` && !visible(select('#resume-analysis-file')),
    'Recommendations should display on their own results page')
  const sentRecommendation = requests.findLast(({ url }) => url.endsWith('/recommendations/analyze'))
  expect(sentRecommendation.body.outgoing_text === editedResume &&
    requests.findLast(({ url }) => url.endsWith('/recommendations/approve')).body.outgoing_text === editedResume,
    'Approval and provider request should use the exact edited preview')
  const recommendationCards = [...visibleResult().querySelectorAll('.recommendation-card')]
  expect(recommendationCards.length === 3, 'Every returned role should have one card')
  const [primary, minimal] = recommendationCards
  for (const detail of [longRecommendationTitle, 'Why this role?',
    'Skills you have', 'Skills to develop', 'Practice deploying a small application.',
    'Qualification limitations', 'Production deployment is not evidenced.', 'Professional experience in reporting is not established.']) {
    expect(primary.textContent.includes(detail), 'Recommendation detail is missing')
  }
  expect(visibleResult().textContent.includes('Actual openings and eligibility'), 'Eligibility guidance is missing')
  expect(!visibleResult().querySelector('button, blockquote') &&
    !/Supporting resume evidence|Evidence [0-9]+/.test(visibleResult().textContent),
    'Recommendation cards should not display numbered evidence or a separate evidence section')
  const explanation = primary.querySelector('.recommendation-reasons p')
  expect(primary.querySelectorAll('.recommendation-reasons p').length === 1 &&
    explanation.textContent === `Built a tracker. ${longRecommendationReason}` &&
    explanation.scrollHeight <= explanation.clientHeight &&
    primary.querySelector('h4').scrollWidth <= primary.querySelector('h4').clientWidth,
    'Long titles and complete explanations should fit without clipping')
  expect(!minimal.textContent.includes('Skills to develop') && !minimal.textContent.includes('Qualification limitations'),
    'Empty optional sections should be omitted')
  const demonstrated = primary.querySelector('.recommendation-badges li')
  const development = primary.querySelector('.recommendation-badges-development li')
  const badges = demonstrated.parentElement
  expect(badges.children.length === recommendationSkills.length && development.parentElement.children.length === 1 &&
    getComputedStyle(badges).flexWrap === 'wrap' && getComputedStyle(badges).paddingInlineStart === '0px' &&
    getComputedStyle(demonstrated).listStyleType === 'none' &&
    demonstrated.getBoundingClientRect().width < badges.getBoundingClientRect().width &&
    getComputedStyle(demonstrated).borderRadius === getComputedStyle(development).borderRadius,
    'Uneven skill groups should use compact, wrapping pills without bullets or indentation')
  expect(getComputedStyle(primary).backgroundColor === 'rgb(255, 255, 255)' &&
    getComputedStyle(primary.querySelector('.recommendation-card-heading')).backgroundColor === 'rgba(0, 0, 0, 0)',
    'Card headings should share the white card surface')
  expect(getComputedStyle(button('Start a New Analysis')).backgroundColor === 'rgb(121, 82, 217)',
    'Start a New Analysis should use the primary button style')
  const skillGroups = [...primary.querySelector('.recommendation-skills').children]
    .map((group) => group.getBoundingClientRect())
  if (matchMedia('(max-width: 40rem)').matches) {
    expect(skillGroups[1].top >= skillGroups[0].bottom, 'Mobile skill groups should stack')
  } else {
    expect(skillGroups[0].top === skillGroups[1].top, 'Desktop skill groups should sit side by side')
  }
  expect(document.documentElement.scrollWidth === document.documentElement.clientWidth,
    'Recommendation cards should not cause horizontal page overflow')
  await backToFeatures()
  expect(!visibleResult(), 'Landing page showed a result')
  const callsBeforeRedirect = counts()
  for (const retired of [matching, comparison]) {
    await go(`#/${retired}`, 'AI Career Assistant')
    await until(() => location.hash === `#/${assistant}`, 'A retired matching URL was not replaced')
    expect(!select('#job-matching-file, #job-comparison-file, #job-description-heading'),
      'A manual matching form is still mounted')
  }
  expect(counts() === callsBeforeRedirect, 'Opening retired URLs sent an AI request')

  await navigate(assistant, 'AI Career Assistant')
  await go(`#/${analysis}/results`, 'AI Job Recommendations')
  expect(visibleResult()?.textContent.includes('Python'), 'Navigation lost the analysis')
  button('Start a New Analysis').click()
  await until(() => visible(select('#resume-analysis-file')) && !visibleResult(), 'Starting over did not reopen an empty review')
  expect(!button(analysisAction) && button('Upload and Review').disabled &&
    select('#resume-analysis-file').form.querySelector('input[type=radio]').checked,
    'Starting over kept the previous upload or privacy selection')
  await go(`#/${analysis}/results`, 'AI Job Recommendations')
  await until(() => [...document.querySelectorAll('a')].some((link) => visible(link) && link.textContent === 'Start a resume review'), 'Cleared results route did not return to its empty state')
  expect(!visibleResult(), 'Privacy edit retained old recommendations')

  await go(`#/${analysis}`, 'AI Job Recommendations')
  await until(() => visible(select('#resume-analysis-file')), 'Recommendation upload did not reopen')
  choosePdf(select('#resume-analysis-file'), 'resume-analysis.pdf')
  button('Upload and Review').click()
  await until(() => button(analysisAction), 'Protected recommendation review did not reopen')
  button(analysisAction).click()
  await until(() => select('dialog.recommendation-resume-confirm-dialog[open]'), 'Protected recommendation confirmation did not open')
  const protectedResume = resume + '\ncandidate@example.invalid'
  const beforeProtectedSend = counts()
  const protectedDialog = select('dialog.recommendation-resume-confirm-dialog[open]')
  expect(protectedDialog.querySelector('h3').textContent === 'Confirm your resume' &&
    protectedDialog.textContent.includes('Use your reviewed resume with approved privacy changes to generate job recommendations?') &&
    protectedDialog.textContent.includes('NVIDIA will receive your reviewed resume text') &&
    !protectedDialog.querySelector('pre') && counts() === beforeProtectedSend,
    'Hide mode confirmation must retain consent copy without duplicating the reviewed resume')
  button('Confirm and Generate Recommendations').click()
  await until(() => visibleResult(), 'Confirmed protected recommendation did not render')
  expect(counts() === beforeProtectedSend + 1 &&
    requests.findLast(({ url }) => url.endsWith('/recommendations/analyze')).body.outgoing_text === protectedResume,
    'Hide mode must send the exact approved draft only once')
  button('Start a New Analysis').click()
  await until(() => visible(select('#resume-analysis-file')), 'Protected recommendation did not reset')

  await navigate(assistant, 'AI Career Assistant')
  await navigate(discovery, 'AI Job Matching & Career Roadmap')
  const discoveryFlow = select('.discovery-workflow')
  const discoveryCards = [...discoveryFlow.querySelectorAll('.recommendation-privacy-card')]
  expect(discoveryCards.length === 2 && discoveryCards[0].querySelector('input').checked &&
    discoveryCards.map((card) => card.textContent).join('|') === privacyCards.map((card) => card.textContent).join('|') &&
    discoveryCards.map((card) => card.querySelector('svg path').getAttribute('d')).join('|') ===
      privacyCards.map((card) => card.querySelector('svg path').getAttribute('d')).join('|') &&
    discoveryCards[0].querySelector('input').name !== hideRadio.name,
    'Discovery must use identical privacy cards with an independent Hide-default group')
  expect(!select(`a[href="#/${matching}"]`) && !select(`a[href="#/${comparison}"]`),
    'A visible link still points to retired manual matching')
  choosePdf(select('#discovery-file'), 'fictional-resume.pdf')
  expect(select('#discovery-country').value === 'JP', 'A new workflow should default to Japan')
  await until(() => select('#discovery-location').textContent.includes('Tokyo Prefecture, Japan') &&
    !button('Upload and Review').disabled, 'The default prefecture did not resolve from the catalog')
  fill('#discovery-country', 'BR')
  const openPicker = () => select('#discovery-location').click()
  openPicker()
  await until(() => discoveryFlow.querySelector('[role="status"]')?.textContent === 'Loading locations…',
    'Location picker did not announce loading')
  await until(() => button('São Paulo, Brazil'), 'The Brazilian city did not appear automatically')
  button('São Paulo, Brazil').click()
  await until(() => !button('Upload and Review').disabled, 'Valid city should enable review')
  fill('#discovery-country', 'US')
  openPicker()
  await until(() => discoveryFlow.querySelector('.discovery-location-options [role="alert"]')
    ?.textContent.includes(usingMockConfig ? 'mock backend may be out of date' : 'Could not load locations'),
  'A catalog error should explain how to recover')
  fill('#discovery-country', 'DE')
  expect(button('Upload and Review').disabled && !select('#discovery-location').textContent.includes('São Paulo'),
    'Country changes must clear the previous location')
  openPicker()
  await until(() => discoveryFlow.querySelector('.discovery-location-options [role="alert"]'),
    'Catalog errors should be actionable')
  expect(button('Retry locations') && button('Upload and Review').disabled,
    'The error state should allow a retry with upload disabled')
  button('Retry locations').click()
  await until(() => button('Berlin, Germany'), 'An explicit retry did not recover the location list')
  fill('#discovery-country', 'JP')
  openPicker()
  await until(() => button('Tokyo, Japan') && button('More locations'), 'Browse options did not appear without typing')
  button('More locations').click()
  await until(() => button('Osaka, Japan'), 'More locations did not append the next page')
  expect(button('Tokyo, Japan'), 'Pagination discarded earlier choices')
  fill('.discovery-location-options input', 'missing')
  await until(() => discoveryFlow.querySelector('[role="status"]')?.textContent.includes('No cities or regions found'),
    'Empty search should show an explanation')
  fill('.discovery-location-options input', 'Tokyo')
  await until(() => button('Tokyo, Japan') && !button('Osaka, Japan'), 'Search filter did not replace the browse results')
  const queryInput = select('.discovery-location-options input')
  queryInput.focus()
  queryInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
  expect(document.activeElement === button('Tokyo, Japan'), 'ArrowDown should move focus from search to the option')
  button('Tokyo, Japan').click()
  await until(() => !select('.discovery-location-options') && document.activeElement === select('#discovery-location'),
    'Selecting a location should close the dropdown and restore focus')
  expect(select('#discovery-location').textContent.includes('Tokyo, Japan') &&
    requests.some(({ url, body }) => url.endsWith('/discovery/locations') &&
      body.country === 'JP' && body.name === 'Tokyo' && body.offset === 0),
    'Tokyo should stay selected after a Japan-scoped search')
  await until(() => !button('Upload and Review').disabled, 'Upload and location did not enable review')
  discoveryCards[1].querySelector('input').click()
  expect(discoveryCards[1].querySelector('input').checked, 'Keep did not select in discovery')
  button('Upload and Review').click()
  await until(() => discoveryFlow.querySelector('[aria-label="Exact resume text"]')?.textContent.includes('alex@example.test'),
    'Keep did not preserve the original discovery resume')
  expect(requests.findLast(({ url }) => url.endsWith('/discovery/preview')).body.privacy === 'keep',
    'Discovery did not submit Keep')
  const keepPreview = discoveryFlow.querySelector('[aria-label="Exact resume text"]')
  expect(keepPreview.textContent === resume + '\nalex@example.test' && !keepPreview.querySelector('button') &&
    !button('Keep') && !button('Replace') && !button('Find matching jobs') &&
    discoveryFlow.textContent.includes('original resume text for job matching'),
    'Keep should show the original text without privacy highlights or a search action before confirmation')
  const beforeKeepConfirmation = requests.length
  const keepTrigger = button('Confirm and Continue')
  const keepDialog = discoveryFlow.querySelector('.discovery-search-confirm-dialog')
  const [goBack, confirmKeep] = keepDialog.querySelectorAll('button')
  keepTrigger.focus()
  keepTrigger.click()
  expect(keepDialog.open && document.activeElement === goBack && !button('Find matching jobs') &&
    document.getElementById(keepDialog.getAttribute('aria-labelledby')).textContent === 'Confirm your resume' &&
    document.getElementById(keepDialog.getAttribute('aria-describedby')).textContent === 'Use your original resume, including personal information, to find matching jobs?',
    'Keep confirmation should open a named modal with focus on Go Back')
  goBack.click()
  expect(!keepDialog.open && document.activeElement === keepTrigger, 'Go Back should restore review focus')
  keepTrigger.click()
  keepDialog.dispatchEvent(new Event('cancel', { cancelable: true }))
  expect(!keepDialog.open && document.activeElement === keepTrigger, 'Escape dismissal should restore review focus')
  expect(requests.length === beforeKeepConfirmation, 'Dismissing the modal sent a request')
  button('Edit resume').click()
  await until(() => discoveryFlow.querySelector('textarea'), 'Keep review did not allow editing')
  const editedKeepResume = resume + '\nalex@example.test\nWrote unit tests.'
  editResume(discoveryFlow.querySelector('textarea'), editedKeepResume)
  button('Done editing').click()
  await until(() => discoveryFlow.querySelector('[aria-label="Exact resume text"]')?.textContent === editedKeepResume,
    'Keep did not display the exact edited draft')
  expect(requests.length === beforeKeepConfirmation, 'Keep edits sent a request before approval')
  searchOutcomes.push('quota')
  keepTrigger.click()
  expect(confirmKeep.textContent === 'Confirm & Find Jobs', 'Keep modal did not name the search action')
  confirmKeep.click()
  confirmKeep.click()
  await until(() => discoveryFlow.querySelector('[role="alert"]')?.textContent.includes('rate or credit limit'),
    'Keep confirmation did not run the search or show the mocked error')
  const keepRequests = requests.slice(beforeKeepConfirmation)
  expect(keepRequests.map(({ url }) => url.split('/').at(-1)).join(',') === 'draft,search' &&
    keepRequests[1].body.outgoing_text === editedKeepResume && keepRequests[1].body.location_id === 1850147 &&
    !button('Find matching jobs') && !keepDialog.open && !keepTrigger.disabled,
    'Keep confirmation must submit the approved draft exactly once and leave recovery available')
  const cancellationsBefore = requests.length
  button('Back to Upload').click()
  await until(() => select('#discovery-file'), 'Discovery could not return to upload')
  expect(requests.slice(cancellationsBefore).every(({ url }) => url.endsWith('/close')),
    'Cancelling resume review requested consent or called a provider workflow')
  discoveryFlow.querySelector('input[type=radio][value=hide]').click()
  choosePdf(select('#discovery-file'), 'updated-discovery-resume.pdf')
  expect(!button('Find matching jobs'), 'Changing the file should require a new review')
  button('Upload and Review').click()
  await until(() => discoveryFlow.querySelector('[aria-label="Exact resume text"]')?.textContent === resume + '\nWrote unit tests.\ncandidate@example.invalid',
    'Replacement PDF did not show a fresh protected preview')
  button('Back to Upload').click()
  await until(() => select('#discovery-file'), 'Could not discard the replacement preview')
  choosePdf(select('#discovery-file'), 'fictional-resume.pdf')
  button('Upload and Review').click()
  const protectedDiscoveryResume = resume + '\ncandidate@example.invalid'
  await until(() => discoveryFlow.querySelector('[aria-label="Exact resume text"]')?.textContent === protectedDiscoveryResume,
    'Hide did not preserve the protected discovery preview')
  expect(requests.findLast(({ url }) => url.endsWith('/discovery/preview')).body.privacy === 'hide',
    'Discovery did not submit Hide')
  const matchingBackRequestCount = requests.length
  workflowBack().click()
  await until(() => visible(select('#discovery-file')), 'Matching Back did not reopen upload')
  expect(select('#discovery-country').value === 'JP' && select('#discovery-location').textContent.includes('Tokyo, Japan') &&
    !button('Upload and Review').disabled &&
    select('#discovery-file').form.textContent.includes('fictional-resume.pdf'),
    'Matching Back lost the selected location or PDF')
  expect(requests.slice(matchingBackRequestCount).every(({ url }) => url.endsWith('/close')), 'Back submitted the matching resume')
  button('Upload and Review').click()
  await until(() => discoveryFlow.querySelector('[aria-label="Exact resume text"]'), 'Retained matching PDF did not reopen review')
  const discoveryCalls = (action) => requests.filter(({ url }) => url.endsWith('/discovery/' + action))
  const beforeHideSearch = discoveryCalls('search').length
  const beforeHideDraft = discoveryCalls('draft').length
  expect(beforeHideSearch === 1 && discoveryCalls('analyze').length === 0,
    'Uploading disclosed content to an external service')
  async function verifyDiscoveryReview() {
    await until(() => button('Find matching jobs') && !button('Find matching jobs').disabled, 'Resume review did not enable search')
    const previews = discoveryFlow.querySelectorAll('[aria-label="Exact resume text"]')
    expect(!select('dialog[open]') && previews.length === 1 && previews[0].textContent === protectedDiscoveryResume &&
      discoveryFlow.textContent.includes('Novinity checks this text locally') &&
      !discoveryFlow.textContent.includes('Job search titles') && !discoveryFlow.textContent.includes('Search Details') &&
      discoveryFlow.textContent.includes('Tokyo, Japan') &&
      discoveryCalls('approve-resume').length === 0 && discoveryCalls('analyze-resume').length === 0,
      'Job discovery should have a single local review and never depend on NVIDIA resume analysis')
  }
  await verifyDiscoveryReview()
  const discoveryPreview = discoveryFlow.querySelector('[aria-label="Exact resume text"]')
  const finding = discoveryPreview.querySelector('button[title="Review"]')
  expect(finding?.textContent === 'Python', 'Only the uncertain text should be highlighted in the resume')
  finding.click()
  await until(() => button('Keep'), 'Clicking a highlight did not open Keep or Replace')
  button('Keep').click()
  await until(() => !discoveryPreview.querySelector('button[title="Review"]'), 'Keeping a finding did not clear its highlight')
  expect(discoveryPreview.textContent === protectedDiscoveryResume, 'Keeping a finding changed the text')
  button('Edit resume').click()
  await until(() => discoveryFlow.querySelector('textarea'), 'Discovery edit control did not open')
  const discoveryDraft = discoveryFlow.querySelector('textarea')
  const editedDiscoveryResume = protectedDiscoveryResume + '\nWrote unit tests.'
  editResume(discoveryDraft, editedDiscoveryResume)
  expect(discoveryCalls('draft').length === beforeHideDraft && discoveryCalls('search').length === beforeHideSearch,
    'Editing alone must not submit the draft or trigger job discovery')
  const find = button('Find matching jobs')
  find.focus()
  const beforeHideConfirmation = requests.length
  find.click()
  const hideDialog = discoveryFlow.querySelector('.discovery-search-confirm-dialog[open]')
  const [hideGoBack] = hideDialog.querySelectorAll('button')
  expect(document.activeElement === hideGoBack &&
    document.getElementById(hideDialog.getAttribute('aria-describedby')).textContent ===
      'Use your reviewed resume with approved privacy changes to find matching jobs?' &&
    requests.length === beforeHideConfirmation, 'Opening Hide confirmation must preserve the draft without sending a request')
  hideGoBack.click()
  expect(!hideDialog.open && document.activeElement === find && requests.length === beforeHideConfirmation,
    'Go Back should restore Hide review focus without searching')
  confirmHideSearch({ doubleClick: true })
  await until(() => discoveryFlow.querySelector('.discovery-results li'), 'Keyword results did not open')
  expect(discoveryCalls('search').length === beforeHideSearch + 1 && discoveryCalls('search').at(-1).body.country === 'JP' &&
    discoveryCalls('draft').at(-1).body.outgoing_text === editedDiscoveryResume &&
    discoveryCalls('search').at(-1).body.outgoing_text === editedDiscoveryResume &&
    discoveryCalls('search').at(-1).body.location_id === 1850147 &&
    discoveryCalls('search').at(-1).body.location_seal === 'location-seal' &&
    discoveryCalls('search').at(-1).body.roles.join() === 'software engineer' &&
    discoveryCalls('analyze').length === 0 && discoveryCalls('approve').length === 0,
    'Search should use the selected location once and never request NVIDIA matching')
  const ranked = discoveryFlow.querySelector('.discovery-results li')
  const actions = ranked.querySelector('.discovery-result-actions')
  const [postingLink, roadmapLink] = actions.querySelectorAll('a')
  expect(ranked.textContent.includes('#1 Software Engineer') && !ranked.textContent.includes('%') &&
    ranked.querySelector('time')?.dateTime === '2026-11-26' &&
    ranked.textContent.includes('Why this job?') &&
    ranked.querySelector('[aria-label="Skills found in your resume"] li')?.textContent === 'Python' &&
    ranked.querySelector('[aria-label="Skills to develop"] li')?.textContent === 'Git' &&
    ranked.textContent.includes('weren’t evidenced in your resume') &&
    ranked.querySelector('[aria-label="Preferred skills"] li')?.textContent === 'Linux' &&
    !ranked.textContent.includes('Alternative qualifications') &&
    postingLink.textContent.trim() === 'Open Job Posting' &&
    postingLink.href === 'https://example.invalid/jobs/100' && postingLink.target === '_blank' &&
    roadmapLink.textContent === 'View Roadmap' && ranked.lastElementChild === actions &&
    ranked.scrollWidth <= ranked.clientWidth &&
    discoveryFlow.querySelector('[aria-label="Other discovered postings"]').textContent.includes('Insufficient skill data'),
    'Compact cards should preserve posting details, skill guidance, and the bottom action row without overflow')
  const beforeFocus = requests.length
  postingLink.focus()
  expect(document.activeElement === postingLink, 'Posting link should accept keyboard focus')
  roadmapLink.focus()
  expect(document.activeElement === roadmapLink && requests.length === beforeFocus,
    'Roadmap link should accept keyboard focus without making requests')
  const otherRanked = discoveryFlow.querySelectorAll('.discovery-results > li')[1]
  const roadmapCalls = (action) => requests.filter(({ url }) => url.endsWith('/roadmap/' + action)).length
  const approvalsBefore = roadmapCalls('approve')
  const analysisBefore = roadmapCalls('analyze')
  const openRoadmap = async (card, rank, title, alreadyOpen = false) => {
    const before = requests.length
    card.querySelector('a[aria-label^="View Roadmap"]').click()
    await until(() => location.hash.endsWith('/roadmap/' + rank) &&
      visible(select('section.resume-review:not([hidden]) .matching-roadmap')), 'Roadmap page did not open')
    const page = select('section.resume-review:not([hidden]) .matching-roadmap').closest('section.resume-review')
    expect(page.querySelector('h1').textContent === title + ' Career Roadmap' && !visible(discoveryFlow) &&
      requests.length === before + (alreadyOpen ? 0 : 1) &&
      (alreadyOpen || (requests.at(-1).url.endsWith('/discovery/open-roadmap') && requests.at(-1).body.rank === rank)),
      'Opening a roadmap should prepare the selected job once without generating an AI result')
    return page
  }
  const backToJobs = async page => {
    [...page.querySelectorAll('a')].find(a => a.textContent === 'Back to Recommended Jobs').click()
    await until(() => visible(discoveryFlow), 'Roadmap Back did not restore results')
  }
  expect(discoveryCalls('open-roadmap').length === 0, 'Results should not allocate roadmap sessions')
  roadmapStoreFull = true
  roadmapLink.click()
  await until(() => discoveryFlow.querySelector('[role="alert"]')?.textContent.includes('Too many active reviews or roadmaps'),
    'Roadmap capacity error was not explained')
  expect(visible(ranked) && roadmapCalls('analyze') === analysisBefore, 'Roadmap capacity hid search results or started generation')
  roadmapStoreFull = false
  const firstRoadmap = await openRoadmap(ranked, 1, 'Software Engineer')
  const groups = firstRoadmap.querySelector('.discovery-skill-groups')
  const [found, develop, note] = groups.children
  const tags = develop.querySelector('.discovery-skill-tags')
  const pill = tags.firstElementChild
  expect(found.getBoundingClientRect().bottom <= develop.getBoundingClientRect().top &&
    note.getBoundingClientRect().top >= tags.getBoundingClientRect().bottom &&
    firstRoadmap.querySelector('.matching-roadmap').getBoundingClientRect().top >= note.getBoundingClientRect().bottom &&
    getComputedStyle(tags).display === 'flex' && getComputedStyle(tags).flexWrap === 'wrap' &&
    getComputedStyle(tags).paddingInlineStart === '0px' && getComputedStyle(pill).listStyleType === 'none' &&
    pill.getBoundingClientRect().width < tags.getBoundingClientRect().width,
    'Roadmap should stack the skill groups and show compact, bullet-free pills above the note and action plan')
  button('Generate My Roadmap').click()
  await until(() => select('dialog[open]'), 'First roadmap consent did not open')
  button('Cancel').click()
  expect(roadmapCalls('approve') === approvalsBefore && roadmapCalls('analyze') === analysisBefore,
    'Cancelling roadmap consent sent an analysis')
  button('Generate My Roadmap').click()
  await until(() => select('dialog[open]'), 'First roadmap consent did not reopen')
  const sendRoadmap = button('Allow and Generate')
  sendRoadmap.click()
  sendRoadmap.click()
  await until(() => firstRoadmap.querySelector('.roadmap-categories'), 'First roadmap did not render')
  expect(!firstRoadmap.textContent.includes('%') &&
    firstRoadmap.querySelector('.roadmap-categories').textContent.includes('Git'),
    'First roadmap must use its own requirements without exposing a score')
  await backToJobs(firstRoadmap)
  const secondRoadmap = await openRoadmap(otherRanked, 2, 'Backend Engineer')
  expect([...secondRoadmap.querySelectorAll('.discovery-result-meta span')].map((item) => item.textContent).join('|') ===
    'Fictional Employer|Tokyo, Japan|Hybrid - Tokyo',
    'Roadmap should place the explicit work arrangement alongside the company and location')
  button('Generate My Roadmap').click()
  await until(() => select('dialog[open]'), 'Second roadmap consent did not open')
  expect(select('dialog[open]').textContent.includes(JSON.parse(secondDiscoveryRoadmap.outgoing).position),
    'The consent summary did not show the selected position')
  button('Allow and Generate').click()
  await until(() => secondRoadmap.querySelector('.roadmap-categories'), 'Second roadmap did not render')
  const approved = requests.filter(({ url }) => url.endsWith('/roadmap/approve')).at(-1)
  expect(roadmapCalls('approve') === approvalsBefore + 2 && roadmapCalls('analyze') === analysisBefore + 2 &&
    roadmapCalls('analyze-covered') === 0 && !secondRoadmap.textContent.includes('%') &&
    approved.body.outgoing_text === secondDiscoveryRoadmap.outgoing,
    'Both jobs must have separately approved roadmaps with the exact selected assessment')
  const [skills, project] = secondRoadmap.querySelectorAll('.roadmap-category')
  expect(project.textContent.includes('Project Suggestions') && project.textContent.includes('PostgreSQL sandbox') &&
    project.textContent.includes('Learning outcome:') && skills.textContent.includes('Skills & Certifications') &&
    skills.textContent.includes('PostgreSQL') && skills.querySelectorAll('.roadmap-certification').length === 1 &&
    skills.querySelector('.roadmap-certification').textContent.includes('AWS Certified Cloud Practitioner'),
    'Both categories must show content for the selected job and show only available certifications')
  const projectTags = [...project.querySelectorAll('.roadmap-project-tags')].map((list) => list.textContent)
  expect(secondRoadmap.querySelector('.roadmap-results-heading')?.textContent.trim() === 'Your Career Roadmap' &&
    projectTags.join('|') === 'PostgreSQL|SQL',
    'Each project should tag only explicitly named skills without matching SQL inside PostgreSQL')
  const projectBounds = project.getBoundingClientRect()
  const skillBounds = skills.getBoundingClientRect()
  expect(matchMedia('(max-width: 720px)').matches ? skillBounds.bottom <= projectBounds.top :
    skillBounds.right <= projectBounds.left && Math.abs(projectBounds.top - skillBounds.top) < 1,
    'Roadmap cards should sit side by side on larger screens and stack on smaller screens')
  button('View My Roadmap').click()
  await until(() => !visible(project), 'View My Roadmap should collapse the roadmap')
  button('View My Roadmap').click()
  await until(() => visible(project), 'View My Roadmap should reopen the roadmap')
  await backToJobs(secondRoadmap)
  await openRoadmap(ranked, 1, 'Software Engineer', true)
  expect(visible(firstRoadmap.querySelector('.roadmap-categories')), 'Returning to a roadmap lost its results')
  await backToJobs(firstRoadmap)
  expect(document.documentElement.scrollWidth === document.documentElement.clientWidth,
    'Discovery results overflowed on this viewport')
  await backToFeatures()
  await navigate(analysis, 'AI Job Recommendations')
  expect(!visible(ranked) && !visibleResult() && visible(select('#resume-analysis-file')),
    'Switching features exposed another workflow’s results')
  await navigate(assistant, 'AI Career Assistant')
  await navigate(discovery, 'AI Job Matching & Career Roadmap')

  controlledDiscovery = true
  button('Start a new search').click()
  await until(() => visible(select('#discovery-file')), 'Controlled upload did not open')
  choosePdf(select('#discovery-file'), 'fictional-resume.pdf')
  await until(() => !button('Upload and Review').disabled, 'Controlled upload stayed disabled')
  button('Upload and Review').click()
  await verifyDiscoveryReview()
  searchOutcomes.push('local_rate_limit', 'unavailable', 'quota')
  const beforeRateLimit = discoveryCalls('search').length
  confirmHideSearch()
  await until(() => discoveryFlow.querySelector('[role="alert"]')?.textContent.includes('Wait a minute'),
    'Local search rate limit was not explained')
  expect(discoveryCalls('search').length === beforeRateLimit + 1 && !button('Find matching jobs').disabled,
    'A pre-search rate limit should allow an explicit retry without another review')
  for (const [message, nextToken] of [
    ['temporarily unavailable', 'replacement-unavailable'],
    ['rate or credit limit', 'replacement-quota'],
  ]) {
    const count = discoveryCalls('search').length
    const search = button('Find matching jobs')
    confirmHideSearch({ doubleClick: true })
    if (nextToken === 'replacement-unavailable') {
      await until(() => releaseSearchResponse && search.disabled &&
        discoveryFlow.querySelector('[role="status"]')?.textContent === 'Finding matching jobs…',
      'Pending search did not show the loading state or disable submission')
      expect(discoveryCalls('search').length === count + 1 &&
        !discoveryFlow.querySelector('[role="alert"]'), 'Pending search was duplicated or showed an early error')
      releaseSearchResponse()
    }
    await until(() => discoveryFlow.querySelector('[role="alert"]')?.textContent.includes(message), 'Search error was not explained')
    expect(discoveryCalls('search').length === count + 1 &&
      discoveryFlow.textContent.includes('Tokyo, Japan') && !button('Find matching jobs').disabled &&
      !discoveryFlow.querySelector('[role="status"]'),
      'Search failure lost the location or submission was repeated')
    const previousToken = discoveryCalls('search').at(-1).body.approval_token
    expect(previousToken !== nextToken, 'Search must use the prior single-use token')
  }
  confirmHideSearch()
  await until(() => discoveryFlow.querySelector('.discovery-results li'), 'Controlled keyword results did not open')
  expect(discoveryCalls('search').at(-1).body.approval_token === 'replacement-quota',
    'Explicit retry did not use the replacement approval')
  expect(discoveryCalls('search').at(-1).body.experience_level === 'early_career' &&
    discoveryCalls('search').at(-1).body.search_titles.join(', ') === 'junior software engineer, software engineer' &&
    discoveryCalls('analyze').length === 0, 'Keyword matching should use the approved search without NVIDIA matching')

  roadmapProviderUnavailable = true
  const currentJob = discoveryFlow.querySelector('.discovery-results li')
  const recoveryRoadmap = await openRoadmap(currentJob, 1, 'Software Engineer')
  const previousAnalyses = roadmapCalls('analyze')
  button('Generate My Roadmap').click()
  await until(() => select('dialog[open]'), 'Fallback path skipped NVIDIA consent')
  button('Allow and Generate').click()
  await until(() => button('Generate Local Roadmap'), 'Provider timeout did not offer local recovery')
  button('Generate Local Roadmap').click()
  await until(() => recoveryRoadmap.textContent.includes('Local roadmap (non-AI)'), 'Local plan did not render')
  expect(roadmapCalls('analyze') === previousAnalyses + 1 && !recoveryRoadmap.textContent.includes('%') &&
    recoveryRoadmap.textContent.includes('Git'), 'Local recovery repeated a provider request or lost match data')
  roadmapProviderUnavailable = false
  await backToJobs(recoveryRoadmap)

  onlyUnassessablePostings = true
  button('Start a new search').click()
  await until(() => visible(select('#discovery-file')), 'Unassessable-only upload did not open')
  choosePdf(select('#discovery-file'), 'fictional-resume.pdf')
  await until(() => !button('Upload and Review').disabled, 'Unassessable-only upload stayed disabled')
  button('Upload and Review').click()
  await verifyDiscoveryReview()
  confirmHideSearch()
  await until(() => discoveryFlow.querySelector('.discovery-results li'), 'Role-based recommendation did not open')
  const unassessable = discoveryFlow.querySelector('.discovery-results li')
  expect(unassessable.querySelector('a').href === 'https://example.invalid/jobs/105' &&
    unassessable.textContent.includes('does not clearly identify required technical skills') &&
    unassessable.querySelector('[aria-label^="View Roadmap"]') &&
    !unassessable.textContent.includes('%'),
    'A role-based recommendation must retain its link and explain missing job details without a score')

  for (const [outcome, message] of [
    ['empty', 'TheirStack returned no postings'],
    ['processing', 'Novinity could not complete the search'],
    ['local_budget', 'The local job search credit budget has been reached'],
  ]) {
    const back = button('Start a new search') ?? button('Back to Upload')
    back.click()
    await until(() => visible(select('#discovery-file')), 'Error test upload did not open')
    choosePdf(select('#discovery-file'), 'fictional-resume.pdf')
    button('Upload and Review').click()
    await verifyDiscoveryReview()
    searchOutcomes.push(outcome)
    confirmHideSearch()
    await until(() => discoveryFlow.textContent.includes(message), 'Missing search outcome: ' + outcome)
    if (outcome !== 'empty') expect(button('Find matching jobs').disabled, 'Unapproved search retry was enabled')
  }

  await auth.signOut()
  root.unmount()
  history.replaceState(null, '', '/auth/callback?next=https://elsewhere.test#error=access_denied&error_description=private-fixture')
  root = mount()
  await until(() => select('.application-auth')?.textContent.includes('cancelled or denied'), 'Denied Google sign-in did not return to login')
  expect(location.pathname === '/' && location.search === '' && location.hash === '#/login' &&
    !authText().includes('private-fixture'), 'Callback did not scrub provider details or ignored destination')
  button('Continue with Google').click()
  await until(() => authText().includes('Google sign-in could not be completed'), 'OAuth initiation error was not recoverable')
  expect(!authText().includes(privateAuthError.message) && !button('Log In').disabled, 'OAuth failure blocked email login or exposed details')

  googleStartError = false
  const google = button('Continue with Google')
  google.click()
  google.click()
  await until(() => google.disabled, 'Google sign-in did not show pending state')
  expect(googleCalls === 2, 'Duplicate clicks started another OAuth flow')
  window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))
  await until(() => !google.disabled, 'Browser Back did not restore OAuth controls')

  root.unmount()
  history.replaceState(null, '', '/auth/callback?code=expired-fixture')
  root = mount()
  await until(() => select('.application-auth')?.textContent.includes('Google sign-in could not be completed'),
    'Expired callback was not handled without a session')
  expect(!button('Add application') && location.search === '', 'Expired callback opened protected data or kept the code')

  root.unmount()
  history.replaceState(null, '', '/auth/callback#access_token=fixture-b')
  changeSession(sessionsByEmail['user-b@example.test'], 'SIGNED_IN')
  root = mount()
  await until(() => button('Add application') && location.hash === '#/applications',
    'Google callback did not restore the Supabase session')
  expect(requests.findLast(({ url }) => url === '/applications').token === 'Bearer fixture-b' &&
    location.pathname === '/', 'Google sign-in did not use the existing protected account request')

}

async function runWithFeaturesDisabled() {
  const discovery = 'ai-career-assistant/job-matching/discover'
  history.replaceState(null, '', '/#/ai-career-assistant/job-matching')
  changeSession(sessionsByEmail['user-b@example.test'], 'SIGNED_IN')
  createRoot(select('#root')).render(createElement(App, { applicationAuth: auth }))
  await until(() => location.hash === '#/ai-career-assistant', 'Opening a retired route should redirect on first load')
  location.hash = '#/' + discovery
  await until(() => visible(select('.discovery-workflow')), 'Signed-in discovery route did not load')
  if (variant === 'normal-disabled') {
    expect(select('.discovery-workflow').textContent.includes('Automatic job discovery is currently unavailable.') &&
      !select('#discovery-file'), 'Disabled discovery exposed its upload form')
  } else {
    expect(select('#discovery-country').value === 'JP', 'Discovery should default to Japan')
    await until(() => select('#discovery-location')?.textContent.includes('Tokyo Prefecture, Japan'),
      'Discovery could not resolve Tokyo Prefecture')
    choosePdf(select('#discovery-file'), 'fictional-resume.pdf')
    await until(() => !button('Upload and Review')?.disabled, 'Discovery upload did not enable')
    button('Upload and Review').click()
    await until(() => button('Find matching jobs') && !button('Find matching jobs').disabled, 'Local review did not enable search')
    confirmHideSearch()
    await until(() => select('.discovery-results li'), 'Keyword ranking should work with NVIDIA matching disabled')
    const search = requests.find(({ url }) => url.endsWith('/discovery/search')).body
    expect(search.country === 'JP' && search.location_id === 1850144 && search.location_seal === 'prefecture-seal',
      'Default search should send the sealed Tokyo Prefecture selection')
    expect(!requests.some(({ url }) => /\/discovery\/(?:approve-resume|analyze-resume)$/.test(url)),
      'Discovery only mode called NVIDIA resume analysis')
  }
  expect(!requests.some(({ url }) => /\/(?:matching\/|discovery\/(?:approve|analyze)$)/.test(url)),
    'Disabled matching or roadmap issued a provider workflow request')
}

async function runDemo() {
  const demoNvidia = variant === 'demo-nvidia'
  history.replaceState(null, '', '/?demo=jobs' + (demoNvidia ? '&nvidia-roadmap=1' : '') +
    '#/ai-career-assistant/job-matching/discover')
  changeSession(sessionsByEmail['user-b@example.test'], 'SIGNED_IN')
  createRoot(select('#root')).render(createElement(App, { applicationAuth: auth }))
  await until(() => select('#discovery-file'), 'Demo upload did not open with live flags disabled')
  expect(select('#discovery-country').value === 'JP', 'Demo should default to Japan')
  await until(() => select('#discovery-location')?.textContent.includes('Tokyo Prefecture, Japan'),
    'Demo should resolve the default prefecture')
  select('#discovery-location').click()
  await until(() => button('Tokyo, Tokyo, Japan'), 'Fictional demo location missing')
  button('Tokyo, Tokyo, Japan').click()
  choosePdf(select('#discovery-file'), 'fictional-resume.pdf')
  button('Upload and Review').click()
  await until(() => button('Find matching jobs') && !button('Find matching jobs').disabled, 'Demo review did not enable search')
  confirmHideSearch()
  const cardSelector = '.discovery-workflow .discovery-results > li.discovery-result-card'
  await until(() => select(cardSelector), 'Fictional results did not appear')
  const cards = [...document.querySelectorAll(cardSelector)]
  expect(!requests.some(({ url }) => url.includes('/demo-roadmap')), 'Search created a roadmap session before job selection')
  expect(cards.length === 3 && cards.every((card, index) =>
    card.textContent.includes('Fictional test posting') && card.querySelector('h3').textContent.startsWith('#' + (index + 1)) &&
    !card.textContent.includes('%') &&
    !card.querySelector('[target="_blank"]')), 'Demo ranking, fictional labels, or links were wrong')
  const skillsLabel = 'Skills found in your resume'
  const pills = (card, label) => [...card.querySelectorAll(`ul[aria-label="${label}"] > li`)]
    .map((pill) => pill.textContent)
  expect(pills(cards[1], skillsLabel).join(', ') === (demoNvidia ? 'Python, PostgreSQL' : 'Python') &&
    pills(cards[1], 'Skills to develop').join(', ') === (demoNvidia ? 'Docker, Redis' : 'Rust'),
    'Demo backend role should display the expected matched and missing skills in separate groups')
  const unmatchedGroup = [...cards[2].querySelectorAll('.discovery-skill-group')]
    .find((group) => group.querySelector('h4')?.textContent === skillsLabel)
  expect(unmatchedGroup?.querySelector('p')?.textContent === 'None identified' &&
    pills(cards[2], skillsLabel).length === 0, 'Demo role with no matched skills should show the empty state')
  for (const card of cards) {
    card.querySelector('a[aria-label^="View Roadmap"]').click()
    await until(() => visible([...document.querySelectorAll('h1')].find((h) =>
      h.textContent === card.querySelector('h3').textContent.replace(/^#\d+ /, '') + ' Career Roadmap')), 'Wrong demo roadmap opened')
    button('Generate My Roadmap').click()
    if (demoNvidia) {
      await until(() => select('dialog[open]'), 'Normal NVIDIA consent did not open for the fictional job')
      const { body } = requests.findLast(({ url }) => url.includes('/demo-roadmap'))
      const position = JSON.parse(demoRoadmaps.get(body.job_id).outgoing).position
      expect(select('dialog[open]').textContent.includes(position) &&
        card.querySelector('h3').textContent.endsWith(position),
        'Preview did not match the selected fictional job')
      expect(!requests.some(({ url }) => /\/roadmap\/(?:approve|analyze)$/.test(url)),
        'Opening consent submitted a generation request')
      button('Cancel').click()
    } else {
      await until(() => [...document.querySelectorAll('.matching-roadmap p')].some((p) =>
        visible(p) && p.textContent.includes('Local roadmap (non-AI)')), 'Demo local roadmap was not generated')
    }
    const back = [...document.querySelectorAll('a')].find((link) =>
      visible(link) && link.textContent === 'Back to Recommended Jobs')
    expect(back, 'Demo roadmap has no back link')
    back.click()
    await until(() => visible(card), 'Demo results lost after navigating back')
  }
  expect(requests.filter(({ url }) => url.includes('/discovery/')).every(({ url }) => url.includes('?demo=true')) &&
    requests.filter(({ url }) => url.includes('/matching/roadmap/')).length === (demoNvidia ? 3 : 0),
    'Demo contacted a live workflow')
  expect(requests.filter(({ url }) => url.includes('/demo-roadmap')).length === (demoNvidia ? 3 : 0),
    'Each fictional job should create its own roadmap snapshot')
}

(['demo', 'demo-nvidia'].includes(variant) ? runDemo() :
  variant === 'normal-disabled' || variant === 'discovery-only' ? runWithFeaturesDisabled() : run()).then(
  () => { select('#test-result').textContent = 'PASS' },
  (error) => { select('#test-result').textContent = `FAIL: ${error.stack ?? error.message}` },
)
