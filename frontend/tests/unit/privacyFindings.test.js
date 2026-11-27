import assert from 'node:assert/strict'
import test from 'node:test'
import { choosePrivacyFinding, createRecommendationDraft, parsePrivacyFindings, reviewDraftSegments } from '../../src/features/resume-review/privacyFindings.js'
import { editDraft } from '../../src/features/resume-review/resumeDraft.js'

const original = '🚀 Ruby Lee\r\nGo Ito'
const ruby = { start: 2, end: 10, original_span: 'Ruby Lee', category: 'PERSON', suggested_action: 'replace' }
const go = { start: 12, end: 18, original_span: 'Go Ito', category: 'PERSON', suggested_action: 'review' }

test('highlights Unicode code-point offsets and preserves uncertain findings', () => {
  const review = parsePrivacyFindings({ original_text: original, detected_items: [ruby, go] }, original)
  assert.deepEqual(review.findings, [
    { originalSpan: 'Ruby Lee', category: 'PERSON', action: 'replace' },
    { originalSpan: 'Go Ito', category: 'PERSON', action: 'review' },
  ])
  assert.deepEqual(review.segments.map(({ text, replace, review }) => [text, replace, review]), [
    ['🚀 ', false, false], ['Ruby Lee', true, false], ['\r\n', false, false], ['Go Ito', false, true],
  ])
})

test('separates overlapping replace and review highlights without duplicating text', () => {
  const overlap = { ...ruby, start: 7, end: 14, original_span: 'Lee\r\nGo', suggested_action: 'review' }
  const result = parsePrivacyFindings({ original_text: original, detected_items: [overlap, ruby] }, original)
  assert.equal(result.segments.map(({ text }) => text).join(''), original)
  assert.deepEqual(result.segments.filter(({ replace, review }) => replace && review).map(({ text }) => text), ['Lee'])
})

test('rejects stale text, mismatched spans, invalid offsets and unknown actions', () => {
  assert.throws(() => parsePrivacyFindings({ original_text: 'different', detected_items: [] }, original))
  for (const bad of [{ start: 3 }, { end: 99 }, { original_span: 'Someone else' }, { suggested_action: 'ignore' }]) {
    assert.throws(() => parsePrivacyFindings({
      original_text: original, detected_items: [{ ...ruby, ...bad }],
    }, original))
  }
})

test('Keep and Replace edit the exact uncertain span after an automatic replacement', () => {
  const replacement_text = 'Jordan Sampleton'
  const review = { detected_items: [{ ...ruby, replacement_text }, { ...go, replacement_text }] }
  const initial = '🚀 Jordan Sampleton\r\nGo Ito'
  const draft = createRecommendationDraft(review, original, initial, true)
  assert.deepEqual(reviewDraftSegments(draft), [{ text: '🚀 Jordan Sampleton\r\n' }, { text: 'Go Ito', index: 1 }])
  const kept = choosePrivacyFinding(draft, 1, false)
  assert.equal(kept.text, initial)
  assert.deepEqual(reviewDraftSegments(kept), [{ text: initial }])
  const replaced = choosePrivacyFinding(draft, 1, true)
  assert.equal(replaced.text, '🚀 Jordan Sampleton\r\nJordan Sampleton')
  assert.deepEqual(reviewDraftSegments(replaced), [{ text: replaced.text }])
  assert.equal(choosePrivacyFinding(replaced, 1, false).text, initial)
  const edited = editDraft(draft, initial.replace('Go Ito', 'Candidate'))
  assert.deepEqual(reviewDraftSegments(edited), [{ text: edited.text }])
  assert.equal(choosePrivacyFinding(edited, 1, true).text, edited.text)
  assert.deepEqual(createRecommendationDraft(review, original, 'wrong draft', true).items, [])
})
