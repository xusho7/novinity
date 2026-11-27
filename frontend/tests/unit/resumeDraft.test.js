import assert from 'node:assert/strict'
import test from 'node:test'
import {
  applyRecheck, createDraft, decideGroup, decideRedaction, editDraft, groupDetections,
  manualReviewCategories, originalSegments, privacyChecklistCategories, previewRedactions, remainingDetections, restorationWarning,
  reviewStatus, updatedSegments,
} from '../../src/features/resume-review/resumeDraft.js'

function sampleDraft() {
  return createDraft({
    original_text: '📄 Alex alex@example.com',
    detected_items: [
      { start: 2, end: 6, replacement_text: '[PERSON]', status: 'automatic_redaction' },
      { start: 7, end: 23, replacement_text: '[EMAIL_ADDRESS]', status: 'review_required' },
    ],
  })
}

test('converts server offsets after an emoji and warns when information is restored', () => {
  let draft = sampleDraft()
  assert.equal(draft.text, '📄 [PERSON] alex@example.com')
  assert.equal(restorationWarning(draft), '')
  draft = decideRedaction(draft, 0, false)
  assert.equal(draft.text, '📄 Alex alex@example.com')
  assert.match(restorationWarning(draft), /personal information was restored/i)
  draft = decideRedaction(draft, 0, true)
  assert.equal(restorationWarning(draft), '')
})

test('manual edits elsewhere survive redaction and restoration decisions', () => {
  let draft = sampleDraft()
  draft = editDraft(draft, 'Notes: ' + draft.text)
  draft = decideRedaction(draft, 1, true)
  assert.equal(draft.text, 'Notes: 📄 [PERSON] [EMAIL_ADDRESS]')
  draft = decideRedaction(draft, 1, false)
  assert.equal(draft.text, 'Notes: 📄 [PERSON] alex@example.com')
  assert.match(restorationWarning(draft), /restored/i)
})

test('editing a detection directly detaches its checkbox without overwriting text', () => {
  const draft = editDraft(sampleDraft(), '📄 Candidate alex@example.com')
  assert.equal(draft.items[0].range, null)
  assert.equal(decideRedaction(draft, 0, false), draft)
  assert.equal(decideRedaction(draft, 1, true).text, '📄 Candidate [EMAIL_ADDRESS]')
})

test('groups a street and city but keeps a separate street independent', () => {
  const original = '📄 123 Example Street, Seattle\n44 Sample Road'
  const detections = ['123 Example Street', 'Seattle', '44 Sample Road'].map((value, index) => {
    const start = Array.from(original.slice(0, original.indexOf(value))).length
    return {
      start, end: start + value.length, category: 'ADDRESS', replacement_text: '[ADDRESS]',
      status: index === 0 ? 'automatic_redaction' : 'review_required',
    }
  })
  const draft = createDraft({ original_text: original, detected_items: detections })
  const groups = groupDetections(draft, original)
  assert.deepEqual(groups.map(({ text, indices }) => [text, indices]), [
    ['123 Example Street, Seattle', [0, 1]], ['44 Sample Road', [2]],
  ])
  const hidden = decideGroup(draft, groups[0].indices, true)
  assert.equal(hidden.text, '📄 [ADDRESS], [ADDRESS]\n44 Sample Road')
  assert.equal(decideGroup(hidden, groups[0].indices, false).text, original)
})

test('group decisions preserve manual edits to a detached address part', () => {
  const original = '123 Example Street, Seattle'
  const detected_items = [
    { start: 0, end: 18, category: 'ADDRESS', replacement_text: '[ADDRESS]', status: 'automatic_redaction' },
    { start: 20, end: 27, category: 'ADDRESS', replacement_text: '[ADDRESS]', status: 'review_required' },
  ]
  const draft = createDraft({ original_text: original, detected_items })
  const edited = editDraft(draft, '[ADDRESS], Pacific Northwest')
  assert.equal(decideGroup(edited, [0, 1], false).text, '123 Example Street, Pacific Northwest')
})

test('shows only earlier detections that still occur in the outgoing preview', () => {
  const draft = { items: [
    { original: 'Seattle', category: 'ADDRESS' },
    { original: 'alex@example.com', category: 'EMAIL_ADDRESS' },
    { original: 'Seattle', category: 'ADDRESS' },
  ] }
  assert.deepEqual(remainingDetections(draft, 'Based in Seattle. [EMAIL_ADDRESS]'), [
    { category: 'ADDRESS', text: 'Seattle' },
  ])
})

test('lists four checklist categories while keeping links available for advanced review', () => {
  assert.deepEqual(privacyChecklistCategories, ['PERSON', 'EMAIL_ADDRESS', 'PHONE_NUMBER', 'ADDRESS'])
  const original = 'https://example.com'
  const draft = createDraft({ original_text: original, detected_items: [
    { start: 0, end: original.length, category: 'URL', replacement_text: '[URL]', status: 'automatic_redaction' },
  ] })
  const [link] = groupDetections(draft, original)
  assert.equal(privacyChecklistCategories.includes(link.category), false)
  assert.equal(decideGroup(draft, link.indices, false).text, original)
})

test('keeps the original highlights while hide and restore update the complete edited draft', () => {
  const review = {
    original_text: 'Email: alex@example.com\nProjects: Cloud Lab',
    detected_items: [
      { start: 7, end: 23, category: 'EMAIL_ADDRESS', replacement_text: '[EMAIL_ADDRESS]', status: 'automatic_redaction' },
    ],
  }
  const draft = createDraft(review)
  const edited = editDraft(draft, draft.text + ' using Git and Linux')
  const restored = decideGroup(edited, [0], false)
  assert.equal(restored.text, 'Email: alex@example.com\nProjects: Cloud Lab using Git and Linux')
  assert.equal(decideGroup(restored, [0], true).text, edited.text)
  assert.deepEqual(originalSegments(review).filter(({ item }) => item).map(({ text }) => text), ['alex@example.com'])
  assert.equal(originalSegments(review).map(({ text }) => text).join(''), review.original_text)
})

test('highlights hidden, uncertain, and restored values without changing editable text', () => {
  const initial = sampleDraft()
  assert.deepEqual(updatedSegments(initial).filter(({ status }) => status), [
    { text: '[PERSON]', status: 'hidden' },
    { text: 'alex@example.com', status: 'review' },
  ])
  const restored = decideRedaction(initial, 0, false)
  const edited = editDraft(restored, 'Notes\n' + restored.text)
  assert.deepEqual(updatedSegments(edited).filter(({ status }) => status), [
    { text: 'Alex', status: 'visible' },
    { text: 'alex@example.com', status: 'review' },
  ])
  assert.equal(updatedSegments(edited).map(({ text }) => text).join(''), edited.text)
  const detached = editDraft(edited, edited.text.replace('Alex', 'Candidate'))
  assert.equal(reviewStatus(detached.items[0]), 'review')
  assert.deepEqual(updatedSegments(detached).filter(({ status }) => status), [
    { text: 'alex@example.com', status: 'review' },
  ])
})

test('recognized phones start hidden and manual checks stay visible with independent controls', () => {
  const values = [
    ['090-1234-5678', 'PHONE_NUMBER'], ['Northstar University', 'SCHOOL'],
    ['Canyon Works', 'ORGANIZATION'], ['@avery_demo', 'USERNAME'],
    ['https://www.linkedin.com/in/avery-example', 'URL'],
  ]
  const original = values.map(([value]) => value).join('\n')
  const detected_items = values.map(([value, category], index) => ({
    category, start: original.indexOf(value), end: original.indexOf(value) + value.length,
    replacement_text: `[${category}]`, status: index ? 'review_required' : 'automatic_redaction',
  }))
  const draft = createDraft({ original_text: original, detected_items })
  assert.equal(draft.text, original.replace(values[0][0], '[PHONE_NUMBER]'))
  assert.deepEqual(draft.items.filter(({ category }) => manualReviewCategories.includes(category))
    .map(reviewStatus), ['review', 'review', 'review', 'review'])
  const hiddenSchool = decideRedaction(draft, 1, true)
  assert.equal(reviewStatus(hiddenSchool.items[1]), 'hidden')
  const restoredSchool = decideRedaction(hiddenSchool, 1, false)
  assert.equal(reviewStatus(restoredSchool.items[1]), 'visible')
  const restoredPhone = decideRedaction(restoredSchool, 0, false)
  assert.equal(reviewStatus(restoredPhone.items[0]), 'visible')
  assert.equal(restoredPhone.text, original)
  assert.deepEqual(updatedSegments(restoredPhone).filter(({ status }) => status).map(({ status }) => status),
    ['visible', 'visible', 'review', 'review', 'review'])
})

test('adds recheck controls at Unicode offsets and preserves previous choices and manual text', () => {
  const draft = decideRedaction(sampleDraft(), 0, false)
  const prefixed = editDraft(draft, '📌 Email: new@example.com\n' + draft.text)
  const edited = editDraft(prefixed, prefixed.text + '\nLocation: TOKYO')
  const codePoints = Array.from(edited.text)
  const detections = [
    ['new@example.com', 'EMAIL_ADDRESS', 'automatic_redaction'],
    ['TOKYO', 'ADDRESS', 'review_required'],
  ].map(([value, category, status]) => {
    const start = Array.from(edited.text.slice(0, edited.text.indexOf(value))).length
    assert.equal(codePoints.slice(start, start + value.length).join(''), value)
    return { start, end: start + value.length, category, status, replacement_text: `[${category}]` }
  })
  const checked = applyRecheck(edited, edited.text, detections, 3)
  assert.equal(checked.text, edited.text.replace('new@example.com', '[EMAIL_ADDRESS]'))
  assert.equal(checked.items[0].original, 'Alex')
  assert.equal(reviewStatus(checked.items[0]), 'visible')
  assert.deepEqual(updatedSegments(checked).filter(({ status }) => status).map(({ text, status }) => [text, status]), [
    ['[EMAIL_ADDRESS]', 'hidden'], ['Alex', 'visible'], ['alex@example.com', 'review'], ['TOKYO', 'review'],
  ])
  assert.equal(decideRedaction(checked, 2, false).text, edited.text)
})

test('reports only recheck placeholders that survive into the exact preview alongside server replacements', () => {
  const text = '📌 new@example.com'
  const draft = applyRecheck({ text, items: [] }, text, [
    { start: 2, end: 17, category: 'EMAIL_ADDRESS', status: 'automatic_redaction', replacement_text: '[EMAIL_ADDRESS]' },
  ], 1)
  const phone = { category: 'PHONE_NUMBER', original_value: '090-1234-5678', replacement_text: '[PHONE_NUMBER]' }
  const preview = { retained_placeholder_starts: [2], redactions: [phone] }
  assert.deepEqual(previewRedactions(draft, preview), [
    { category: 'EMAIL_ADDRESS', original_value: 'new@example.com', replacement_text: '[EMAIL_ADDRESS]' },
    phone,
  ])
  assert.deepEqual(previewRedactions(draft, { ...preview, retained_placeholder_starts: [] }), [phone])
  const manuallyHidden = decideRedaction(decideRedaction(draft, 0, false), 0, true)
  assert.deepEqual(previewRedactions(manuallyHidden, preview), [phone])
})
