import assert from 'node:assert/strict'
import test from 'node:test'
import mockConfig, { mockBackendGuard } from '../../vite.mock.config.js'
import {
  analysisMode, approvedAnalysisPayload, approvedComparisonPayload, requestJobRecommendations, requestJobComparison, requestJobMatching,
} from '../../src/services/resumeAnalysis.js'

test('live analysis requires explicit opt-in and isolated mock mode takes precedence', () => {
  assert.equal(analysisMode({ DEV: true }), 'disabled')
  assert.equal(analysisMode({ DEV: false, CAREERFORGE_MOCK_ANALYSIS: true }), 'disabled')
  assert.equal(analysisMode({ VITE_CAREERFORGE_LIVE_AI: 'true' }), 'live')
  assert.equal(analysisMode({
    DEV: true, CAREERFORGE_MOCK_ANALYSIS: true, VITE_CAREERFORGE_LIVE_AI: 'true',
  }), 'mock')
})

test('recommendations opt-in works in development and production without enabling Job Comparison', () => {
  const local = { DEV: true, VITE_CAREERFORGE_LIVE_JOB_RECOMMENDATIONS: 'true' }
  assert.equal(analysisMode(local, 'resume-analysis'), 'live')
  assert.equal(analysisMode(local, 'job-comparison'), 'disabled')
  const production = { DEV: false, VITE_NOVINITY_LIVE_JOB_RECOMMENDATIONS: 'true', NOVINITY_MOCK_ANALYSIS: true }
  assert.equal(analysisMode(production, 'resume-analysis'), 'live')
  for (const feature of ['job-comparison', 'job-discovery', 'job-matching', 'job-roadmap']) {
    assert.equal(analysisMode(production, feature), 'disabled')
  }
  assert.equal(analysisMode({ DEV: false }, 'resume-analysis'), 'disabled')
  assert.equal(analysisMode({ ...local, VITE_CAREERFORGE_LIVE_JOB_RECOMMENDATIONS: 'false' }, 'resume-analysis'), 'disabled')
  assert.equal(analysisMode({ ...local, CAREERFORGE_MOCK_ANALYSIS: true }, 'resume-analysis'), 'mock')
  assert.equal(analysisMode({ ...local, VITE_CAREERFORGE_LIVE_AI: 'true' }, 'job-comparison'), 'live')
})

test('maps provider timeouts and job privacy errors without displaying the response body', async () => {
  const failure = (status) => async () => Response.json({ detail: 'private raw data' }, { status })
  await assert.rejects(requestJobRecommendations({}, failure(504)), /did not respond in time.*approve/i)
  await assert.rejects(requestJobComparison({}, failure(422)), /personal contact details/i)
})

test('uses the exact approved snapshot and rejects missing, stale, and expired approval', () => {
  const approval = {
    sessionId: 'fixture-session', version: 2, token: 'fixture-token', deadline: 100,
    outgoingText: '[PERSON]\nBuilt a Python project. ',
  }
  assert.deepEqual(approvedAnalysisPayload(approval, 'fixture-session', 2, 99), {
    session_id: 'fixture-session', version: 2, approval_token: 'fixture-token',
    outgoing_text: '[PERSON]\nBuilt a Python project. ',
  })
  assert.equal(approvedAnalysisPayload(null, 'fixture-session', 2, 99), null)
  assert.equal(approvedAnalysisPayload(approval, 'fixture-session', 3, 99), null)
  assert.equal(approvedAnalysisPayload(approval, 'different-session', 2, 99), null)
  assert.equal(approvedAnalysisPayload(approval, 'fixture-session', 2, 100), null)
})

test('posts the approved fields unchanged and rejects redirects', async () => {
  const payload = { session_id: 'fixture-session', version: 2, approval_token: 'token', outgoing_text: 'Exact text\n' }
  const result = { recommendations: [] }
  const fetchAnalysis = async (url, options) => {
    assert.equal(url, '/resume/workflow/analyze')
    assert.equal(options.method, 'POST')
    assert.equal(options.redirect, 'error')
    assert.deepEqual(JSON.parse(options.body), payload)
    return Response.json(result)
  }
  assert.deepEqual(await requestJobRecommendations(payload, fetchAnalysis), result)
})

test('rejects malformed recommendation cards before rendering', async () => {
  await assert.rejects(requestJobRecommendations({}, async () => Response.json({
    recommendations: [{ title: 'Fictional title', reasons: [] }],
  })), /invalid response/i)
})

test('accepts up to three roles with development skills and rejects malformed results', async () => {
  const card = {
    title: 'Fictional role',
    reasons: [{ reason: 'Built a tracker.', evidence: 'Built a Python tracker.' }],
    matching_skills: [{ skill: 'Python', evidence: 'Built a Python tracker.' }],
    limitations: [],
    skills_to_develop: ['Practice deploying a small application.'],
  }
  const cards = Array.from({ length: 4 }, (_, index) => ({ ...card, title: `Fictional role ${index + 1}` }))
  for (const count of [0, 1, 2, 3]) {
    const valid = { recommendations: cards.slice(0, count) }
    assert.deepEqual(await requestJobRecommendations({}, async () => Response.json(valid)), valid)
  }
  for (const recommendations of [cards, [{ ...card, skills_to_develop: [' '] }], [{ ...card, skills_to_develop: undefined }]]) {
    await assert.rejects(requestJobRecommendations({}, async () => Response.json({ recommendations })), /invalid response/i)
  }
})

test('keeps transport errors private and asks for fresh approval', async () => {
  for (const fetchAnalysis of [
    async () => { throw new Error('private raw data') },
    async () => Response.json({ detail: 'private raw data' }, { status: 403 }),
    async () => Response.json({ detail: 'private raw data' }, { status: 503 }),
    async () => Response.json({ invalid: 'private raw data' }),
  ]) {
    await assert.rejects(requestJobRecommendations({}, fetchAnalysis), (error) => (
      /approve the resume again/i.test(error.message) && !error.message.includes('private raw data')
    ))
  }
})

test('mock proxy is development-only and rewrites away from the production analysis path', () => {
  assert.throws(() => mockConfig({ command: 'build' }), /only for the local/)
  assert.throws(() => mockConfig({ command: 'serve', isPreview: true }), /only for the local/)
  const config = mockConfig({ command: 'serve' })
  const proxy = Object.values(config.server.proxy)[0]
  assert.equal(proxy.target, 'http://127.0.0.1:8001')
  assert.equal(proxy.rewrite('/resume/workflow/analyze'), '/__novinity_mock/resume/workflow/analyze')
  assert.equal(proxy.rewrite('/resume/workflow/compare'), '/__novinity_mock/resume/workflow/compare')
})

test('comparison uses current job values and exact approved resume, and rejects incomplete jobs', async () => {
  const approval = {
    sessionId: 'fixture-session', version: 1, token: 'token', deadline: 100,
    outgoingText: '[PERSON]\nBuilt a tracker. ',
  }
  const job = { company: 'Clinic', position: 'Coordinator', description: ' Required: Schedule volunteers.\n' }
  const payload = approvedComparisonPayload(approval, 'fixture-session', 1, job, 99)
  assert.equal(payload.outgoing_text, approval.outgoingText)
  assert.equal(payload.job.description, 'Required: Schedule volunteers.')
  assert.equal(approvedComparisonPayload(approval, 'fixture-session', 2, job, 99), null)
  assert.equal(approvedComparisonPayload(approval, 'fixture-session', 1, { ...job, description: ' ' }, 99), null)
  const result = {
    job_requirements: [], demonstrated_skills: [], strengths: [], prioritized_skills: [],
    learning_roadmap: [], demonstration_suggestions: [],
    assessment: { category: null, summary: 'The posting lacks mandatory requirements.' },
  }
  assert.deepEqual(await requestJobComparison(payload, async (url, options) => {
    assert.equal(url, '/resume/workflow/compare')
    assert.equal(options.redirect, 'error')
    assert.deepEqual(JSON.parse(options.body), payload)
    return Response.json(result)
  }), result)
})

test('mock proxy blocks requests to missing, unrelated, or outdated mock servers', async () => {
  async function check(fetchReady) {
    let status
    let forwarded = false
    await mockBackendGuard(fetchReady)({ url: '/resume/workflow/analyze' }, {
      writeHead(code) { status = code },
      end() {},
    }, () => { forwarded = true })
    return { status, forwarded }
  }
  assert.deepEqual(await check(async () => { throw new Error('offline') }), { status: 503, forwarded: false })
  assert.deepEqual(await check(async () => Response.json({ mode: 'live' })), { status: 503, forwarded: false })
  assert.deepEqual(await check(async () => Response.json({ mode: 'novinity-resume-mock-v1' })), { status: 503, forwarded: false })
  assert.deepEqual(await check(async (url, options) => {
    assert.equal(url, 'http://127.0.0.1:8001/__novinity_mock/ready')
    assert.equal(options.redirect, 'error')
    return Response.json({ mode: 'novinity-resume-mock-v2' })
  }), { status: undefined, forwarded: true })
})


test('matching and roadmap are independently opt-in in development and production', () => {
  const flags = { DEV: true, VITE_CAREERFORGE_LIVE_AI: 'true', VITE_CAREERFORGE_LIVE_JOB_RECOMMENDATIONS: 'true' }
  assert.equal(analysisMode(flags, 'job-matching'), 'disabled')
  assert.equal(analysisMode({ ...flags, CAREERFORGE_MOCK_ANALYSIS: true }, 'job-matching'), 'mock')
  const matching = { VITE_CAREERFORGE_LIVE_JOB_MATCHING: 'true' }
  const roadmap = { VITE_CAREERFORGE_LIVE_JOB_ROADMAP: 'true' }
  for (const [feature, own, other] of [
    ['job-matching', matching, roadmap], ['job-roadmap', roadmap, matching],
  ]) {
    assert.equal(analysisMode({ DEV: true }, feature), 'disabled')
    assert.equal(analysisMode({ ...flags, ...own }, feature), 'live')
    assert.equal(analysisMode({ ...flags, ...other }, feature), 'disabled')
    assert.equal(analysisMode({ ...flags, ...own, CAREERFORGE_MOCK_ANALYSIS: true }, feature), 'mock')
    assert.equal(analysisMode({ DEV: false, ...own, CAREERFORGE_MOCK_ANALYSIS: true }, feature), 'live')
    assert.equal(analysisMode({ DEV: false, ...other }, feature), 'disabled')
  }
})

test('matching validates the existing server assessment without recalculating it', async () => {
  const outgoing = { session_id: 'session', version: 1, approval_token: 'token', outgoing_text: 'Exact resume.',
    job: { company: 'Example', position: 'Coordinator', description: 'Exact posting.' } }
  const fixtures = [
    ['strong_match', 100, 5, 5], ['medium_match', 80, 4, 5], ['weak_match', 60, 3, 5],
    ['insufficient_information', null, 0, 0],
  ]
  for (const [category, percentage, fully_demonstrated, total_mandatory] of fixtures) {
    const result = { requirements: [], uncertainty: null,
      assessment: { category, percentage, fully_demonstrated, total_mandatory } }
    assert.deepEqual(await requestJobMatching(outgoing, async (path, options) => {
      assert.equal(path, '/resume/workflow/matching/analyze')
      assert.equal(options.method, 'POST')
      assert.deepEqual(JSON.parse(options.body), outgoing)
      return Response.json(result)
    }), result)
  }
  await assert.rejects(requestJobMatching(outgoing, async () => Response.json({
    requirements: [], uncertainty: null, assessment: { category: 'weak_match', percentage: -20 },
  })), /invalid response/i)
  await assert.rejects(requestJobMatching(outgoing, async () => Response.json({ detail: 'private fixture' },
    { status: 502 })), /approve both inputs again/i)
})

test('matching failures provide fresh approval or upload guidance without exposing provider details', async () => {
  for (const [status, message] of [
    [410, /upload the resume again/i], [403, /approve both inputs again/i],
    [503, /NOVINITY_JOB_MATCHING_LIVE/i], [502, /approve both inputs again/i],
  ]) {
    await assert.rejects(requestJobMatching({}, async () => Response.json(
      { detail: 'private fixture' }, { status },
    )), (error) => message.test(error.message) && !error.message.includes('private fixture') &&
      (status !== 410 || error.status === 410))
  }
})

test('recommendation submission preserves the edited preview and rejects oversized results', async () => {
  const payload = {
    session_id: 'fixture-session', version: 2, approval_token: 'fixture-token',
    outgoing_text: 'Sample Person\nBuilt a tracker. ',
  }
  const card = {
    title: 'Coordinator', reasons: [{ reason: 'Built a tracker.', evidence: 'Built a tracker.' }],
    matching_skills: [{ skill: 'tracker', evidence: 'Built a tracker.' }],
    limitations: [], skills_to_develop: [],
  }
  const request = (status, data) => requestJobRecommendations(payload, async (url, options) => {
    assert.equal(url, '/resume/workflow/recommendations/analyze')
    assert.equal(options.redirect, 'error')
    assert.deepEqual(JSON.parse(options.body), payload)
    return Response.json(data, { status })
  }, 'recommendations/analyze')
  const accepted = { recommendations: [card] }
  assert.deepEqual(await request(200, accepted), accepted)
  await assert.rejects(request(200, { recommendations: Array(4).fill(card) }), /invalid response/i)
  await assert.rejects(request(410, { detail: 'private input' }), (error) =>
    error.status === 410 && !error.message.includes('private input'))
})

test('discovery requires its own explicit opt-in and mock mode wins only in development', () => {
  assert.equal(analysisMode({ DEV: true, VITE_CAREERFORGE_LIVE_JOB_MATCHING: 'true' }, 'job-discovery'), 'disabled')
  assert.equal(analysisMode({ DEV: true, VITE_CAREERFORGE_LIVE_JOB_DISCOVERY: 'true' }, 'job-discovery'), 'live')
  assert.equal(analysisMode({ DEV: true, VITE_CAREERFORGE_LIVE_JOB_DISCOVERY: 'true', CAREERFORGE_MOCK_ANALYSIS: true },
    'job-discovery'), 'mock')
  assert.equal(analysisMode({ DEV: false, VITE_CAREERFORGE_LIVE_JOB_DISCOVERY: 'true' }, 'job-discovery'), 'live')
  for (const value of [undefined, 'false', 'True', true, '1']) {
    assert.equal(analysisMode({ DEV: false, VITE_CAREERFORGE_LIVE_JOB_DISCOVERY: value }, 'job-discovery'), 'disabled')
  }
})

test('Novinity flags take precedence even when empty or explicitly disabled', () => {
  assert.equal(analysisMode({ VITE_NOVINITY_LIVE_JOB_DISCOVERY: 'true' }, 'job-discovery'), 'live')
  for (const value of ['', 'false']) {
    assert.equal(analysisMode({
      VITE_NOVINITY_LIVE_JOB_ROADMAP: value, VITE_CAREERFORGE_LIVE_JOB_ROADMAP: 'true',
    }, 'job-roadmap'), 'disabled')
    assert.equal(analysisMode({
      DEV: false, VITE_NOVINITY_LIVE_JOB_RECOMMENDATIONS: value,
      VITE_CAREERFORGE_LIVE_JOB_RECOMMENDATIONS: 'true', VITE_CAREERFORGE_LIVE_AI: 'true',
    }, 'resume-analysis'), 'disabled')
  }
  assert.equal(analysisMode({ DEV: true, NOVINITY_MOCK_ANALYSIS: false, CAREERFORGE_MOCK_ANALYSIS: true }, 'job-discovery'), 'disabled')
})
