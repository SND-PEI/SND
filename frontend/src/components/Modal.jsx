import { useId, useLayoutEffect, useRef } from 'react'
import Icon from './Icon.jsx'
import './Modal.css'

function Modal({ title, onClose, size = 'md', children }) {
  const dialogRef = useRef(null)
  const titleId = useId()

  // Before the effects of the children: the network diagram measures its size in one.
  useLayoutEffect(() => {
    dialogRef.current.showModal()
  }, [])

  function handleBackdropClick(e) {
    if (e.target === dialogRef.current) onClose()
  }

  return (
    <dialog
      ref={dialogRef}
      className={`modal modal--${size}`}
      onClose={onClose}
      onClick={handleBackdropClick}
      aria-labelledby={titleId}
    >
      <div className="modal-card">
        <div className="modal-header">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="modal-close" onClick={onClose} aria-label="Close">
            <Icon name="close" size={20} />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  )
}

export function ConfirmDialog({ title, message, confirmLabel, onConfirm, onCancel, danger = false }) {
  return (
    <Modal title={title} onClose={onCancel} size="sm">
      <p className="modal-subtitle">{message}</p>
      <div className="modal-footer">
        <button type="button" className="btn-secondary" onClick={onCancel} autoFocus>
          Cancel
        </button>
        <button type="button" className={`modal-submit${danger ? ' modal-submit--danger' : ''}`} onClick={onConfirm}>
          {confirmLabel}
        </button>
      </div>
    </Modal>
  )
}

export default Modal
