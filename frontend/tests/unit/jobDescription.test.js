import assert from 'node:assert/strict'
import test from 'node:test'
import { readJobDescription, saveJobDescription, validateJobDescription } from '../../src/services/jobDescription.js'

const listing = {
  company: '地域医療センター',
  position: 'Community Health Coordinator',
  description: 'Coordinate outreach clinics.\n\n- Schedule volunteers\n- Support patient follow-up',
}

test('explains which fields are missing, including whitespace-only input', () => {
  const { errors } = validateJobDescription({ company: '   ', position: '', description: '\n\t' })
  assert.deepEqual(errors, {
    company: 'Enter a company name.',
    position: 'Enter a job position.',
    description: 'Paste or enter a job description.',
  })
})

test('accepts any profession and preserves paragraphs and line breaks', () => {
  const { job, errors } = validateJobDescription({
    company: ` ${listing.company} `,
    position: ` ${listing.position} `,
    description: `\n${listing.description}\n`,
  })
  assert.deepEqual(errors, {})
  assert.deepEqual(job, listing)
})

test('loads a saved job description and replaces it with saved edits', () => {
  const items = new Map()
  const storage = {
    getItem: (key) => items.get(key) ?? null,
    setItem: (key, value) => items.set(key, value),
  }
  assert.equal(readJobDescription(storage), null)
  saveJobDescription(listing, storage)
  assert.deepEqual(readJobDescription(storage), listing)
  const edited = { ...readJobDescription(storage), description: 'Lead a new outreach program.' }
  saveJobDescription(edited, storage)
  assert.deepEqual(readJobDescription(storage), edited)
})

test('handles invalid saved data and reports blocked writes to the caller', () => {
  assert.equal(readJobDescription({ getItem: () => '{' }), null)
  assert.equal(readJobDescription({ getItem: () => JSON.stringify({ company: 'Clinic' }) }), null)
  const blocked = () => { throw new Error('Browser storage unavailable') }
  assert.equal(readJobDescription({ getItem: blocked }), null)
  assert.throws(() => saveJobDescription(listing, { setItem: blocked }), /unavailable/)
})
