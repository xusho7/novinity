import { readMigratedStorage } from './browserStorage.js'

const storageKey = 'novinity.job-description'
const legacyStorageKey = 'careerforge.job-description'

export const jobDescriptionFields = [
  { name: 'company', label: 'Company', error: 'Enter a company name.' },
  { name: 'position', label: 'Position', error: 'Enter a job position.' },
  { name: 'description', label: 'Job description', error: 'Paste or enter a job description.' },
]

export function validateJobDescription(values) {
  const job = {}
  const errors = {}
  for (const { name, error } of jobDescriptionFields) {
    job[name] = typeof values?.[name] === 'string' ? values[name].trim() : ''
    if (!job[name]) errors[name] = error
  }
  return { job, errors }
}

export function readJobDescription(storage) {
  try {
    const stored = JSON.parse(readMigratedStorage(storage ?? globalThis.localStorage, storageKey, legacyStorageKey))
    const { job, errors } = validateJobDescription(stored)
    return Object.keys(errors).length ? null : job
  } catch {
    return null
  }
}

export function saveJobDescription(job, storage = globalThis.localStorage) {
  storage.setItem(storageKey, JSON.stringify(job))
}
