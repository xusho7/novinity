// The old value remains readable if browser storage is full or migration is blocked.
export function readMigratedStorage(storage, key, legacyKey) {
  const current = storage.getItem(key)
  if (current !== null) return current
  const legacy = storage.getItem(legacyKey)
  if (legacy !== null) {
    try {
      storage.setItem(key, legacy)
      storage.removeItem(legacyKey)
    } catch {
      // The current read can still use the old value.
    }
  }
  return legacy
}
