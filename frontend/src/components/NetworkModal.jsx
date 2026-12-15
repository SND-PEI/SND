import Icon from './Icon.jsx'
import Modal from './Modal.jsx'
import { useForm } from '../utils/useForm.js'
import {
  NETWORK_DESCRIPTION_MAX_LENGTH,
  NETWORK_NAME_MAX_LENGTH,
  validateNetwork,
} from '../utils/validation.js'

function NetworkModal({ title, submitLabel, initialValues, summary, onSubmit, onClose }) {
  const { fieldProps, handleSubmit } = useForm(initialValues, validateNetwork)
  const { error: nameError, ...nameProps } = fieldProps('name')
  const { error: descriptionError, ...descriptionProps } = fieldProps('description')

  return (
    <Modal title={title} onClose={onClose}>
      <form onSubmit={handleSubmit(onSubmit)} noValidate>
        <p className="modal-subtitle">Give your configuration a name so it's easy to find later.</p>

        <div className="modal-field">
          <label htmlFor="name">
            Network name <span className="required">*</span>
          </label>
          <input
            {...nameProps}
            className="modal-input"
            placeholder="5G Laboratory Network"
            autoComplete="off"
            autoFocus
            aria-required="true"
            aria-invalid={Boolean(nameError)}
            aria-describedby={nameError ? 'name-count name-error' : 'name-count'}
          />
          <p id="name-count" className="modal-count">
            {nameProps.value.trim().length}/{NETWORK_NAME_MAX_LENGTH} characters
          </p>
          {nameError && (
            <p id="name-error" className="modal-error">
              {nameError}
            </p>
          )}
        </div>

        <div className="modal-field">
          <div className="modal-label-row">
            <label htmlFor="description">Description</label>
            <span className="modal-optional">Optional</span>
          </div>
          <textarea
            {...descriptionProps}
            className="modal-input"
            rows={3}
            aria-invalid={Boolean(descriptionError)}
            aria-describedby={
              descriptionError ? 'description-count description-error' : 'description-count'
            }
          />
          <p id="description-count" className="modal-count">
            {descriptionProps.value.length}/{NETWORK_DESCRIPTION_MAX_LENGTH} characters
          </p>
          {descriptionError && (
            <p id="description-error" className="modal-error">
              {descriptionError}
            </p>
          )}
        </div>

        <p className="network-summary">
          <Icon name="layers" size={16} />
          {summary.join(' · ')}
        </p>

        <div className="modal-footer">
          <button type="button" className="btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="modal-submit">
            {submitLabel}
          </button>
        </div>
      </form>
    </Modal>
  )
}

export default NetworkModal
