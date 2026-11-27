export function originalSegments(review) {
  const characters = Array.from(review.original_text)
  const segments = []
  let cursor = 0
  for (const item of review.detected_items) {
    segments.push({ text: characters.slice(cursor, item.start).join('') })
    segments.push({ text: characters.slice(item.start, item.end).join(''), item })
    cursor = item.end
  }
  segments.push({ text: characters.slice(cursor).join('') })
  return segments
}

export function createDraft(review) {
  let text = ''
  const items = []
  for (const segment of originalSegments(review)) {
    const { item } = segment
    if (!item) {
      text += segment.text
      continue
    }
    const removed = item.status === 'automatic_redaction'
    const value = removed ? item.replacement_text : segment.text
    items.push({
      ...item, original: segment.text, removed,
      range: { start: text.length, end: text.length + value.length },
    })
    text += value
  }
  return { text, items }
}

export function editDraft(draft, text) {
  if (text === draft.text) return draft
  // Treat the changed region as one edit. Decisions outside it retain their anchors.
  let start = 0
  let oldEnd = draft.text.length
  let newEnd = text.length
  while (start < Math.min(oldEnd, newEnd) && draft.text[start] === text[start]) start++
  while (oldEnd > start && newEnd > start && draft.text[oldEnd - 1] === text[newEnd - 1]) {
    oldEnd--
    newEnd--
  }
  const delta = newEnd - oldEnd
  return {
    text,
    items: draft.items.map((item) => {
      if (!item.range || item.range.end <= start) return item
      if (item.range.start < oldEnd) return { ...item, range: null }
      return {
        ...item,
        range: { start: item.range.start + delta, end: item.range.end + delta },
      }
    }),
  }
}

export function applyRecheck(draft, text, detections, version) {
  const current = editDraft(draft, text)
  const offsets = [0]
  for (const character of text) offsets.push(offsets.at(-1) + character.length)
  const additions = detections.map((item) => {
    const range = { start: offsets[item.start], end: offsets[item.end] }
    return {
      ...item, id: `recheck-${version}-${item.start}`, rechecked: true,
      original: text.slice(range.start, range.end), removed: false, range,
    }
  })
  const items = current.items.map((item) => {
    if (!item.range || !additions.some(({ range }) =>
      range.start < item.range.end && item.range.start < range.end)) return item
    return { ...item, range: null }
  })
  return additions.reduce((next, item, index) => (
    item.status === 'automatic_redaction' ? decideRedaction(next, items.length + index, true) : next
  ), { text, items: [...items, ...additions] })
}

export function decideRedaction(draft, index, removed) {
  const target = draft.items[index]
  if (!target.range || target.removed === removed) return draft
  const { start, end } = target.range
  const value = removed ? target.replacement_text : target.original
  const delta = value.length - (end - start)
  return {
    text: draft.text.slice(0, start) + value + draft.text.slice(end),
    items: draft.items.map((item, current) => {
      if (current === index) {
        return {
          ...item, removed, restored: !removed, restoredPreviously: item.restoredPreviously || !removed,
          range: { start, end: start + value.length },
        }
      }
      if (!item.range || item.range.start < end) return item
      return {
        ...item,
        range: { start: item.range.start + delta, end: item.range.end + delta },
      }
    }),
  }
}

export function restorationWarning(draft) {
  return draft.items.some((item) => item.range && item.restored)
    ? 'Personal information was restored to the working text. Review the outgoing copy before approving it.'
    : ''
}

export const reviewStatusLabels = {
  hidden: 'Hidden or replaced',
  review: 'Check manually',
  visible: 'Still visible',
}

export function reviewStatus(item) {
  if (!item.range) return 'review'
  if (item.removed) return 'hidden'
  return item.status === 'review_required' && !item.restored ? 'review' : 'visible'
}

export function updatedSegments(draft) {
  const segments = []
  let cursor = 0
  const positioned = draft.items.filter(({ range }) => range).sort((a, b) => a.range.start - b.range.start)
  for (const item of positioned) {
    const { start, end } = item.range
    segments.push({ text: draft.text.slice(cursor, start) })
    segments.push({ text: draft.text.slice(start, end), status: reviewStatus(item) })
    cursor = end
  }
  segments.push({ text: draft.text.slice(cursor) })
  return segments
}

export const detectionLabels = {
  PERSON: 'Name',
  EMAIL_ADDRESS: 'Email',
  PHONE_NUMBER: 'Phone',
  ADDRESS: 'Address',
  URL: 'Link',
  SCHOOL: 'School or university',
  ORGANIZATION: 'Company or organization',
  USERNAME: 'Username',
}

export const privacyChecklistCategories = ['PERSON', 'EMAIL_ADDRESS', 'PHONE_NUMBER', 'ADDRESS']
export const manualReviewCategories = ['SCHOOL', 'ORGANIZATION', 'USERNAME', 'URL']

export function groupDetections(draft, originalText) {
  const characters = Array.from(originalText)
  const groups = []
  draft.items.forEach((item, index) => {
    const previous = groups.at(-1)
    if (item.category === 'ADDRESS' && previous?.category === 'ADDRESS') {
      const neighbor = draft.items[previous.indices.at(-1)]
      const gap = characters.slice(neighbor.end, item.start).join('')
      const nearbyParts = /^[ \t,]*$/.test(gap) ||
        (/^[ \t,]*\r?\n[ \t]*$/.test(gap) && /^\d/.test(neighbor.original))
      if (gap.length <= 12 && nearbyParts && !/^\d/.test(item.original)) {
        previous.indices.push(index)
        previous.text += ', ' + item.original
        return
      }
    }
    groups.push({ category: item.category, text: item.original, indices: [index] })
  })
  return groups
}

export function decideGroup(draft, indices, removed) {
  return indices.reduce((current, index) => decideRedaction(current, index, removed), draft)
}

export function remainingDetections(draft, outgoingText) {
  const matches = new Map()
  for (const { original, category } of draft.items) {
    if (outgoingText.includes(original)) {
      matches.set(category + original, { category, text: original })
    }
  }
  return [...matches.values()]
}

export function previewRedactions(draft, preview) {
  const retained = new Set(preview.retained_placeholder_starts)
  const recheckRedactions = draft.items
    .filter((item) => item.rechecked && item.status === 'automatic_redaction' &&
      item.removed && !item.restoredPreviously && item.range &&
      retained.has(Array.from(draft.text.slice(0, item.range.start)).length))
    .map((item) => ({
      category: item.category, original_value: item.original, replacement_text: item.replacement_text,
    }))
  return [...recheckRedactions, ...(preview.redactions ?? [])]
}
