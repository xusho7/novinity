import { useEffect, useRef, useState } from 'react'

const statusLabels = {
  applying: 'Applying',
  applied: 'Applied',
  interview: 'Interview',
  offer: 'Offer',
  rejected: 'Rejected',
}

function StatusOptions({ existingStatus }) {
  return (
    <>
      {existingStatus !== undefined && !Object.hasOwn(statusLabels, existingStatus) && (
        <option value={existingStatus}>{existingStatus.trim() ? existingStatus : 'Empty status'}</option>
      )}
      {Object.entries(statusLabels).map(([value, label]) => (
        <option key={value} value={value}>{label}</option>
      ))}
    </>
  )
}

const editFields = [
  { name: 'company', label: 'Company', required: true },
  { name: 'position', label: 'Position', required: true },
  { name: 'status', label: 'Status', required: true },
  { name: 'date_applied', label: 'Date applied' },
  { name: 'expected_response', label: 'Expected response' },
]
const editFormId = 'edit-application-form'

function isDateInputValue(value) {
  if (!value) return true
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith('0000-')) return false
  const date = new Date(value)
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
}

export default function ApplicationsPage({ account }) {
  const sessionSignal = account?.controller.signal
  const guest = !account
  const nextGuestId = useRef(1)
  const [applications, setApplications] = useState([])
  const [loading, setLoading] = useState(!guest)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [saveMessage, setSaveMessage] = useState('')
  const [editingId, setEditingId] = useState(null)
  const [savingEdit, setSavingEdit] = useState(false)
  const [editError, setEditError] = useState('')
  const [editMessage, setEditMessage] = useState('')
  const editTriggerId = useRef(null)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const [deleteMessage, setDeleteMessage] = useState('')
  const deleteDialog = useRef(null)
  const deleteCancelButton = useRef(null)
  const deletePending = useRef(false)
  const applicationsHeading = useRef(null)

  useEffect(() => {
    if (deleteTarget && !deleteDialog.current.open) {
      deleteDialog.current.showModal()
      deleteCancelButton.current.focus()
    }
  }, [deleteTarget])

  useEffect(() => {
    if (editingId === null && editTriggerId.current !== null) {
      document.getElementById(editTriggerId.current)?.focus()
      editTriggerId.current = null
    }
  }, [editingId])

  useEffect(() => {
    if (!account) return
    const controller = new AbortController()

    async function loadApplications() {
      try {
        const response = await account.request('/applications', { signal: controller.signal })
        if (response.status === 401) {
          if (!controller.signal.aborted && !sessionSignal.aborted) {
            setError('Your sign-in could not be verified. Log out and sign in again.')
          }
          return
        }
        if (!response.ok) {
          throw new Error('Request failed')
        }

        const data = await response.json()
        if (!Array.isArray(data)) {
          throw new Error('Expected a list of applications')
        }

        if (!controller.signal.aborted && !sessionSignal.aborted) {
          setApplications(data)
        }
      } catch {
        if (!controller.signal.aborted && !sessionSignal.aborted) {
          setError('Could not load applications. Make sure the backend is running, then reload this page.')
        }
      } finally {
        if (!controller.signal.aborted && !sessionSignal.aborted) {
          setLoading(false)
        }
      }
    }

    loadApplications()
    return () => controller.abort()
  }, [account, sessionSignal])

  async function addApplication(event) {
    event.preventDefault()
    if (loading || saving) return

    const form = event.currentTarget
    const fields = new FormData(form)
    const company = fields.get('company').trim()
    const position = fields.get('position').trim()
    setSaveMessage('')

    if (!company || !position) {
      setSaveError('Enter a company and position. Neither can be blank.')
      form.elements.namedItem(company ? 'position' : 'company').focus()
      return
    }

    const values = {
      company,
      position,
      status: fields.get('status'),
      date_applied: fields.get('date_applied') || null,
      expected_response: fields.get('expected_response') || null,
    }
    setSaveError('')
    if (guest) {
      const application = { ...values, id: nextGuestId.current++ }
      setApplications((current) => [...current, application])
      form.reset()
      setSaveMessage('Application added for this visit.')
      return
    }
    setSaving(true)

    try {
      const response = await account.request('/applications', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(values),
      })

      if (!response.ok) {
        const body = await response.json().catch(() => null)
        const detail = typeof body?.detail === 'string' ? body.detail : ''
        const fallback = response.status === 422
          ? 'Check the form fields and try again.'
          : 'Check that the backend is running and try again.'
        if (!sessionSignal.aborted) setSaveError(`Could not save the application. ${detail || fallback}`)
        return
      }

      const application = await response.json()
      if (sessionSignal.aborted) return
      setApplications((current) => [...current, application])
      form.reset()
      setSaveMessage('Application added.')
    } catch {
      if (!sessionSignal.aborted) setSaveError('Could not confirm the save. Check the connection and reload the list before trying again.')
    } finally {
      if (!sessionSignal.aborted) setSaving(false)
    }
  }

  function finishEdit(message = '') {
    setEditingId(null)
    setEditError('')
    setEditMessage(message)
  }

  async function saveApplicationEdit(event, application) {
    event.preventDefault()
    if (savingEdit || editingId !== application.id) return

    const form = event.currentTarget
    const fields = new FormData(form)
    const changes = {}

    for (const { name, label, required } of editFields) {
      const selected = fields.get(name)
      const value = selected.trim()
      const original = application[name] ?? ''
      const isStatus = name === 'status'
      if (isStatus && selected === original) continue
      if (required && !value) {
        setEditError(`Enter a value for ${label.toLowerCase()}.`)
        form.elements.namedItem(name).focus()
        return
      }
      if (value !== (isStatus ? original : original.trim())) {
        changes[name] = value || null
      }
    }

    if (Object.keys(changes).length === 0) {
      finishEdit('No changes to save.')
      return
    }

    setEditError('')
    if (guest) {
      setApplications((current) => current.map((row) =>
        row.id === application.id ? { ...row, ...changes } : row,
      ))
      finishEdit('Application updated.')
      return
    }
    setSavingEdit(true)

    try {
      const response = await account.request(`/applications/${application.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(changes),
      })

      if (!response.ok) {
        const body = await response.json().catch(() => null)
        const detail = typeof body?.detail === 'string' ? body.detail : ''
        const fallback = response.status === 422
          ? 'Check that changed dates use YYYY-MM-DD and that text fields are filled in.'
          : 'Check that the backend is running and try again.'
        if (!sessionSignal.aborted) setEditError(`Could not save changes. ${detail || fallback}`)
        return
      }

      const updated = await response.json()
      if (sessionSignal.aborted) return
      if (updated?.id !== application.id) {
        throw new Error('Unexpected application ID')
      }
      setApplications((current) => current.map((row) => (
        row.id === application.id ? updated : row
      )))
      finishEdit('Application updated.')
    } catch {
      if (!sessionSignal.aborted) setEditError('Could not confirm the update. Check the connection and try again.')
    } finally {
      if (!sessionSignal.aborted) setSavingEdit(false)
    }
  }

  function closeDeleteDialog() {
    deleteDialog.current.close()
    setDeleteTarget(null)
    setDeleteError('')
  }

  async function confirmDelete() {
    if (!deleteTarget || deletePending.current || editingId !== null) return

    const { id } = deleteTarget
    function finishDelete() {
      setApplications((current) => current.filter((application) => application.id !== id))
      closeDeleteDialog()
      setDeleteMessage('Application deleted.')
      applicationsHeading.current.focus()
    }
    if (guest) {
      finishDelete()
      return
    }
    deletePending.current = true
    setDeleting(true)
    setDeleteError('')

    try {
      const response = await account.request(`/applications/${id}`, { method: 'DELETE' })
      if (sessionSignal.aborted) return
      if (response.status !== 204) {
        const body = await response.json().catch(() => null)
        const detail = typeof body?.detail === 'string' ? body.detail : ''
        const guidance = response.status === 404
          ? 'Reload the list to check whether the application still exists.'
          : 'Try again or cancel.'
        if (!sessionSignal.aborted) setDeleteError(detail ? `${detail} ${guidance}` : `Could not delete the application. ${guidance}`)
        return
      }

      finishDelete()
    } catch {
      if (!sessionSignal.aborted) setDeleteError('Could not confirm deletion. Check your connection and try again, or cancel.')
    } finally {
      deletePending.current = false
      if (!sessionSignal.aborted) setDeleting(false)
    }
  }

  return (
    <>
      <p className="eyebrow">One step closer to your next role</p>
      <h1 tabIndex={-1}>{guest ? 'Guest Mode' : 'Applications'}</h1>
      {guest && <aside className="guest-notice">
        <p>Try the tracker with sample applications. Entries are cleared when you refresh or leave Guest Mode.</p>
        <p><a href="#/signup">Sign Up</a> or <a href="#/login">Log In</a> to save future applications. AI features require an account.</p>
      </aside>}
      <p className="intro">
        A place to organize your job search and keep track of what comes next.
      </p>

      <section className="add-application" aria-labelledby="add-application-heading">
        <h2 id="add-application-heading">Add application</h2>
        <form
          className="application-form"
          onSubmit={addApplication}
          onReset={() => {
            setSaveError('')
            setSaveMessage('')
          }}
        >
          <fieldset disabled={saving} aria-labelledby="add-application-heading">
            <div className="application-fields">
              <label>
                Company
                <input name="company" type="text" required />
              </label>
              <label>
                Position
                <input name="position" type="text" required />
              </label>
              <label>
                Status
                <select name="status" defaultValue="" required>
                  <option value="" disabled>Select a status...</option>
                  <StatusOptions />
                </select>
              </label>
              <label>
                Date applied (optional)
                <input name="date_applied" type="date" />
              </label>
              <label>
                Expected response (optional)
                <input name="expected_response" type="date" />
              </label>
            </div>
            <div className="application-form-actions">
              <button type="submit" disabled={loading || saving}>
                {saving ? 'Saving…' : 'Add application'}
              </button>
              <button type="reset">Clear form</button>
            </div>
          </fieldset>
          {saveError && <p className="error" role="alert">{saveError}</p>}
          {saveMessage && <p className="success" role="status">{saveMessage}</p>}
        </form>
      </section>

      <section className="application-list" aria-labelledby="applications-heading">
        <h2 id="applications-heading" ref={applicationsHeading} tabIndex={-1}>Your applications</h2>

        {editError && <p className="error" role="alert">{editError}</p>}
        {editMessage && <p className="success" role="status">{editMessage}</p>}
        {deleteMessage && <p className="success" role="status">{deleteMessage}</p>}
        {savingEdit && <p role="status">Saving changes…</p>}
        {loading && <p role="status">Loading applications…</p>}
        {!loading && error && <p className="error" role="alert">{error}</p>}
        {!loading && !error && applications.length === 0 && (
          <p role="status">No applications found.</p>
        )}

        {!loading && applications.length > 0 && (
          <div className="table-container" role="region" aria-label="Job applications" tabIndex={0}>
            <table>
              <caption>Saved job applications</caption>
              <thead>
                <tr>
                  <th scope="col">Company</th>
                  <th scope="col">Position</th>
                  <th scope="col">Status</th>
                  <th scope="col">Date applied</th>
                  <th scope="col">Expected response</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {applications.map((application) => {
                  const editing = editingId === application.id
                  const buttonId = `edit-application-${application.id}`

                  return (
                    <tr key={application.id}>
                      {editFields.map(({ name, label, required }) => {
                        const value = application[name] ?? ''
                        const isStatus = name === 'status'
                        // The database can return older text values for expected_response.
                        const useDateInput = editing && !required && isDateInputValue(value)

                        return (
                          <td key={name}>
                            {editing && isStatus ? (
                              <select
                                className="inline-edit-input"
                                form={editFormId}
                                name={name}
                                aria-label={label}
                                defaultValue={value}
                                disabled={savingEdit}
                              >
                                <StatusOptions existingStatus={value} />
                              </select>
                            ) : editing ? (
                              <input
                                className="inline-edit-input"
                                form={editFormId}
                                name={name}
                                aria-label={label}
                                type={useDateInput ? 'date' : 'text'}
                                defaultValue={value}
                                required={required}
                                disabled={savingEdit}
                                autoFocus={name === 'company'}
                              />
                            ) : isStatus && Object.hasOwn(statusLabels, value) ? (
                              <span className="application-status" data-status={value}>{statusLabels[value]}</span>
                            ) : (value || (required ? '' : 'Not set'))}
                          </td>
                        )
                      })}
                      <td>
                        {editing ? (
                          <form
                            className="row-actions"
                            id={editFormId}
                            aria-label={`Edit application at ${application.company}`}
                            onSubmit={(event) => saveApplicationEdit(event, application)}
                          >
                            <button type="submit" disabled={savingEdit}>
                              {savingEdit ? 'Saving…' : 'Save'}
                            </button>
                            <button type="button" disabled={savingEdit} onClick={() => finishEdit()}>
                              Cancel
                            </button>
                          </form>
                        ) : (
                          <div className="row-actions">
                            <button
                              id={buttonId}
                              type="button"
                              aria-label={`Edit ${application.position} at ${application.company}`}
                              disabled={editingId !== null}
                              onClick={() => {
                                editTriggerId.current = buttonId
                                setEditMessage('')
                                setDeleteMessage('')
                                setEditingId(application.id)
                              }}
                            >
                              Edit
                            </button>
                            <button
                              className="delete-button"
                              type="button"
                              aria-label={`Delete ${application.position} at ${application.company}`}
                              disabled={editingId !== null}
                              onClick={(event) => {
                                event.currentTarget.focus()
                                setDeleteMessage('')
                                setEditMessage('')
                                setDeleteTarget(application)
                              }}
                            >
                              Delete
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <dialog
        className="delete-dialog"
        ref={deleteDialog}
        aria-labelledby="delete-heading"
        aria-describedby="delete-description"
        onCancel={(event) => {
          event.preventDefault()
          if (!deletePending.current) closeDeleteDialog()
        }}
      >
        <h2 id="delete-heading">Delete application?</h2>
        <p id="delete-description">
          Delete <strong>{deleteTarget?.position}</strong> at <strong>{deleteTarget?.company}</strong>?
          This deletion is permanent and cannot be undone through Novinity.
        </p>
        {deleteError && <p className="error" role="alert">{deleteError}</p>}
        {deleting && <p role="status">Deleting application…</p>}
        <div className="row-actions">
          <button ref={deleteCancelButton} type="button" disabled={deleting} onClick={closeDeleteDialog}>
            Cancel
          </button>
          <button className="confirm-delete-button" type="button" disabled={deleting} onClick={confirmDelete}>
            Confirm Delete
          </button>
        </div>
      </dialog>
    </>
  )
}
