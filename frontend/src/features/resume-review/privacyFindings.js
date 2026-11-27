import { decideRedaction } from './resumeDraft.js'

export function parsePrivacyFindings(response, extractedText) {
  if (typeof extractedText !== 'string' || response?.original_text !== extractedText ||
    !Array.isArray(response.detected_items)) {
    throw new Error('The privacy findings do not match this resume.')
  }
  // The backend sends Unicode code-point offsets. JavaScript string offsets
  // count UTF-16 units, so keep slicing on the code-point array.
  const text = Array.from(extractedText)
  const boundaries = new Map([[0, [0, 0]], [text.length, [0, 0]]])
  function change(offset, action, count) {
    const delta = boundaries.get(offset) ?? [0, 0]
    delta[action === 'replace' ? 0 : 1] += count
    boundaries.set(offset, delta)
  }

  const findings = response.detected_items.map((item) => {
    if (!item || !Number.isInteger(item.start) || !Number.isInteger(item.end) ||
      item.start < 0 || item.start >= item.end || item.end > text.length ||
      typeof item.category !== 'string' || !item.category.trim() ||
      !['replace', 'review'].includes(item.suggested_action) ||
      text.slice(item.start, item.end).join('') !== item.original_span) {
      throw new Error('The privacy findings could not be aligned with this resume.')
    }
    change(item.start, item.suggested_action, 1)
    change(item.end, item.suggested_action, -1)
    return { category: item.category, originalSpan: item.original_span, action: item.suggested_action }
  })

  const segments = []
  let start = 0
  let replacing = 0
  let reviewing = 0
  for (const end of [...boundaries.keys()].sort((a, b) => a - b)) {
    if (end > start) {
      segments.push({
        text: text.slice(start, end).join(''),
        replace: replacing > 0,
        review: reviewing > 0,
      })
    }
    const [replaceDelta, reviewDelta] = boundaries.get(end)
    replacing += replaceDelta
    reviewing += reviewDelta
    start = end
  }
  return { findings, segments }
}

export function createRecommendationDraft(response, original, outgoing, hide) {
  const offsets = [0]
  for (const character of original) offsets.push(offsets.at(-1) + character.length)
  const items = response.detected_items.map((item) => ({
    original: item.original_span, replacement_text: item.replacement_text,
    action: item.suggested_action,
    range: { start: offsets[item.start], end: offsets[item.end] },
    removed: false,
  }))
  const replacements = response.detected_items.flatMap((item, index) =>
    hide && item.suggested_action === 'replace' ? [items[index]] : [])
  let start = 0
  let rebuilt = ''
  for (const item of replacements) {
    if (item.range.start < start || typeof item.replacement_text !== 'string' || !item.replacement_text) {
      return { text: outgoing, items: [] }
    }
    rebuilt += original.slice(start, item.range.start) + item.replacement_text
    start = item.range.end
  }
  if (rebuilt + original.slice(start) !== outgoing) return { text: outgoing, items: [] }
  return {
    text: outgoing,
    items: items.map((item) => {
      const shift = replacements.filter((replacement) => replacement.range.end <= item.range.start)
        .reduce((delta, replacement) => delta + replacement.replacement_text.length - replacement.original.length, 0)
      const overlaps = replacements.some((replacement) =>
        replacement.range.start < item.range.end && item.range.start < replacement.range.end)
      return {
        ...item,
        range: overlaps || typeof item.replacement_text !== 'string' || !item.replacement_text ? null
          : { start: item.range.start + shift, end: item.range.end + shift },
      }
    }),
  }
}

export function reviewDraftSegments(draft) {
  const ranges = draft.items.flatMap((item, index) => {
    if (item.action !== 'review' || item.decision || !item.range) return []
    const { start, end } = item.range
    return draft.text.slice(start, end) === item.original ? [{ start, end, index }] : []
  }).sort((a, b) => a.start - b.start || b.end - a.end)
  const segments = []
  let cursor = 0
  for (const { start, end, index } of ranges) {
    if (end <= cursor) continue
    if (start > cursor) segments.push({ text: draft.text.slice(cursor, start) })
    segments.push({ text: draft.text.slice(Math.max(cursor, start), end), index })
    cursor = end
  }
  if (cursor < draft.text.length) segments.push({ text: draft.text.slice(cursor) })
  return segments
}

export function choosePrivacyFinding(draft, index, replace) {
  const target = draft.items[index]
  if (!target?.range) return draft
  const { start, end } = target.range
  if (draft.text.slice(start, end) !== (target.removed ? target.replacement_text : target.original)) return draft
  if (target.removed !== replace) {
    draft = decideRedaction({
      ...draft,
      items: draft.items.map((item, i) => i !== index && item.range &&
        item.range.start < end && start < item.range.end ? { ...item, range: null } : item),
    }, index, replace)
  }
  return {
    ...draft,
    items: draft.items.map((item, i) => i === index ? { ...item, decision: replace ? 'replace' : 'keep' } : item),
  }
}
