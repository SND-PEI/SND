import { useEffect, useRef, useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import Icon from './Icon.jsx'
import Modal from './Modal.jsx'
import { saveNetwork } from '../api/savedNetworks.js'
import './SaveNetworkButton.css'

function SaveNetworkButton({ specId, version, defaultName }) {
  const { saved, refreshSavedNetworks } = useOutletContext()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState(defaultName)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const inputRef = useRef(null)
  const existing = saved.items.find((network) => network.spec_id === specId && network.version === version)

  // The dialog focuses its close button when it opens, and ignores autoFocus.
  useEffect(() => {
    if (open) inputRef.current.select()
  }, [open])

  async function handleSubmit(event) {
    event.preventDefault()
    setSaving(true)
    setError('')

    try {
      await saveNetwork(name.trim(), specId, version)
      await refreshSavedNetworks()
      setOpen(false)
    } catch (error) {
      setError(`Could not save the network (HTTP ${error.status ?? 'unknown'}).`)
    } finally {
      setSaving(false)
    }
  }

  if (existing) {
    return (
      <span className="save-network save-network--done" title={`Saved as "${existing.name}"`}>
        <Icon name="check" size={14} />
        Saved
      </span>
    )
  }

  return (
    <>
      <button type="button" className="save-network" onClick={() => setOpen(true)} disabled={saved.loading}>
        <Icon name="bookmark" size={14} />
        Save
      </button>
      {open && (
        <Modal title="Save network" onClose={() => setOpen(false)} size="sm">
          <form onSubmit={handleSubmit}>
            <p className="modal-subtitle">Find it later in Implementations, to open it, change it or deploy it again.</p>
            <label className="save-network-field">
              Name
              <input ref={inputRef} value={name} onChange={(event) => setName(event.target.value)} maxLength={255} />
            </label>
            {error && <p role="alert">{error}</p>}
            <div className="modal-footer">
              <button type="button" className="btn-secondary" onClick={() => setOpen(false)}>
                Cancel
              </button>
              <button type="submit" className="modal-submit" disabled={saving || !name.trim()}>
                {saving ? 'Saving…' : 'Save'}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </>
  )
}

export default SaveNetworkButton
