import { validateJobDescription } from './jobDescription.js'
import { frontendSetting } from './novinityConfig.js'

export function resumeUiText(message) {
  return message.replace(/([rR])ésumé/g, '$1esume')
}

export function analysisMode(env, feature) {
  if (env.DEV && frontendSetting(env, 'MOCK_ANALYSIS', '') === true) return 'mock'
  if (feature === 'job-discovery') {
    return frontendSetting(env, 'LIVE_JOB_DISCOVERY') === 'true' ? 'live' : 'disabled'
  }
  if (feature === 'job-matching') {
    return frontendSetting(env, 'LIVE_JOB_MATCHING') === 'true' ? 'live' : 'disabled'
  }
  if (feature === 'job-roadmap') {
    return frontendSetting(env, 'LIVE_JOB_ROADMAP') === 'true' ? 'live' : 'disabled'
  }
  if (env.DEV && feature === 'resume-analysis') {
    const configured = frontendSetting(env, 'LIVE_JOB_RECOMMENDATIONS')
    if (configured !== undefined) return configured === 'true' ? 'live' : 'disabled'
  }
  return frontendSetting(env, 'LIVE_AI') === 'true' ? 'live' : 'disabled'
}

export function approvedAnalysisPayload(approval, sessionId, version, now = Date.now()) {
  if (!approval || approval.sessionId !== sessionId || approval.version !== version ||
      now >= approval.deadline) return null
  return {
    session_id: approval.sessionId,
    version: approval.version,
    approval_token: approval.token,
    outgoing_text: approval.outgoingText,
  }
}

export function approvedComparisonPayload(approval, sessionId, version, values, now = Date.now()) {
  const payload = approvedAnalysisPayload(approval, sessionId, version, now)
  const { job, errors } = validateJobDescription(values)
  return payload && !Object.keys(errors).length ? { ...payload, job } : null
}

function validRecommendations(items) {
  const text = (value) => typeof value === 'string' && value.trim().length > 0
  const citations = (values, label) => Array.isArray(values) && values.length > 0 &&
    values.every((value) => value && text(value[label]) && text(value.evidence))
  return items.length <= 3 && items.every((item) =>
    item && text(item.title) && citations(item.reasons, 'reason') &&
    citations(item.matching_skills, 'skill') && Array.isArray(item.limitations) &&
    item.limitations.every(text) && Array.isArray(item.skills_to_develop) &&
    item.skills_to_develop.length <= 3 && item.skills_to_develop.every(text))
}

export const matchingCategoryLabels = {
  strong_match: 'Strong Match',
  medium_match: 'Medium Match',
  weak_match: 'Weak Match',
  insufficient_information: 'Insufficient Information',
}

export const matchingStatusLabels = {
  demonstrated: 'Fully demonstrated',
  partially_demonstrated: 'Partially demonstrated',
  not_evidenced: 'Not established by the resume',
}

function validMatchingResult(result) {
  const score = result.assessment
  return score && Object.hasOwn(matchingCategoryLabels, score.category)
    && (score.category === 'insufficient_information' ? score.percentage === null
      : Number.isFinite(score.percentage) && score.percentage >= 0 && score.percentage <= 100)
    && Number.isInteger(score.fully_demonstrated) && score.fully_demonstrated >= 0
    && Number.isInteger(score.total_mandatory) && score.total_mandatory >= score.fully_demonstrated
    && (result.roadmap_snapshot_id == null || (typeof result.roadmap_snapshot_id === 'string'
      && result.roadmap_snapshot_id.length > 0 && score.category !== 'insufficient_information'))
    && (result.uncertainty === null || typeof result.uncertainty === 'string')
    && result.requirements.every((item) => item && typeof item.requirement === 'string'
      && ['mandatory', 'preferred'].includes(item.priority) && Object.hasOwn(matchingStatusLabels, item.status)
      && Array.isArray(item.resume_evidence) && item.resume_evidence.every((quote) => typeof quote === 'string')
      && (item.evidence_gap === null || typeof item.evidence_gap === 'string'))
}

async function requestResult(action, payload, fields, fetchAnalysis) {
  const approvalTarget = action === 'matching/analyze' ? 'both inputs' : 'the resume'
  let response
  try {
    response = await fetchAnalysis(`/resume/workflow/${action}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      redirect: 'error',
    })
  } catch {
    throw new Error(`Could not reach the Novinity server. Approve ${approvalTarget} again before retrying.`)
  }
  if (response.status === 401) {
    throw new Error(`Your sign-in could not be verified. Log out and log in again, then approve ${approvalTarget}.`)
  }
  if (response.status === 410) {
    throw Object.assign(new Error('This review session expired. Upload the resume again.'), { status: 410 })
  }
  if (response.status === 403 || response.status === 409) {
    throw new Error(`Your approval is no longer valid. Review and approve ${approvalTarget} again.`)
  }
  if (response.status === 422 && action === 'compare') {
    throw new Error('Check the job fields for missing information or personal contact details, then approve the resume and retry.')
  }
  if (response.status === 503) {
    if (action === 'matching/analyze') {
      throw new Error('Job matching is unavailable on the backend. For local testing, check NOVINITY_JOB_MATCHING_LIVE and the backend NVIDIA configuration, then approve both inputs again.')
    }
    throw new Error(`AI analysis is unavailable. Check the Novinity server configuration and approve ${approvalTarget} again before retrying.`)
  }
  if (response.status === 504) {
    throw new Error(`The AI provider did not respond in time. Approve ${approvalTarget} again before retrying.`)
  }
  if (response.status === 502) {
    throw new Error(`Novinity could not get a usable result from the AI provider. Approve ${approvalTarget} again before retrying.`)
  }
  if (!response.ok) {
    throw new Error(`The AI request failed. Approve ${approvalTarget} again before retrying.`)
  }
  try {
    const result = await response.json()
    if (!result || !fields.every((field) => Array.isArray(result[field])) ||
        (action === 'compare' && typeof result.assessment?.summary !== 'string') ||
        ((action === 'analyze' || action === 'recommendations/analyze') && !validRecommendations(result.recommendations)) ||
        (action === 'matching/analyze' && !validMatchingResult(result))) {
      throw new Error('Invalid analysis format')
    }
    return result
  } catch {
    throw new Error(`The server returned an invalid response. Approve ${approvalTarget} again before retrying.`)
  }
}

export function requestJobRecommendations(payload, fetchAnalysis = fetch, action = 'analyze') {
  return requestResult(action, payload, ['recommendations'], fetchAnalysis)
}

export function requestJobComparison(payload, fetchAnalysis = fetch) {
  return requestResult('compare', payload, [
    'job_requirements', 'demonstrated_skills', 'strengths', 'prioritized_skills',
    'learning_roadmap', 'demonstration_suggestions',
  ], fetchAnalysis)
}

export function requestJobMatching(payload, fetchAnalysis = fetch) {
  return requestResult('matching/analyze', payload, ['requirements'], fetchAnalysis)
}
