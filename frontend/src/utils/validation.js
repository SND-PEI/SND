export const MIN_PASSWORD_LENGTH = 6
export const MAX_PASSWORD_LENGTH = 128

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function validateEmail(email) {
  const value = email.trim()
  if (!value) return 'Email is required.'
  if (!EMAIL_PATTERN.test(value)) return 'Enter a valid email address.'
  return ''
}

export function validateName(name) {
  const value = name.trim()
  if (!value) return 'Full name is required.'
  if (value.length < 2) return 'Name must be at least 2 characters.'
  if (value.length > 80) return 'Name must be 80 characters or fewer.'
  return ''
}

export function validateNewPassword(password) {
  if (!password) return 'Password is required.'
  if (password.length < MIN_PASSWORD_LENGTH)
    return `Password must be at least ${MIN_PASSWORD_LENGTH} characters.`
  if (password.length > MAX_PASSWORD_LENGTH)
    return `Password must be ${MAX_PASSWORD_LENGTH} characters or fewer.`
  return ''
}

export function validateLogin({ email, password }) {
  return {
    email: validateEmail(email),
    password: password ? '' : 'Password is required.',
  }
}

export function validateSignup({ name, email, password, confirm }) {
  return {
    name: validateName(name),
    email: validateEmail(email),
    password: validateNewPassword(password),
    confirm: !confirm
      ? 'Please confirm your password.'
      : confirm !== password
        ? 'Passwords do not match.'
        : '',
  }
}

const MCC_PATTERN = /^\d{3}$/
const MNC_PATTERN = /^\d{2,3}$/
const DNN_PATTERN = /^[A-Za-z0-9.-]+$/
const CIDR_PATTERN = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\/(\d{1,2})$/

function validateCount(value, label, max = Infinity) {
  const text = String(value).trim()
  if (!text) return `${label} is required.`
  const n = Number(text)
  if (!Number.isInteger(n) || n < 1) return `${label} must be a whole number, 1 or more.`
  if (n > max) return `${label} must be ${max} or less.`
  return ''
}

function validateSubnet(value) {
  const match = CIDR_PATTERN.exec(String(value).trim())
  if (!match) return 'Use the format 10.45.0.0/16.'
  const octets = match.slice(1, 5).map(Number)
  if (octets.some((o) => o > 255) || Number(match[5]) > 32)
    return 'Each number must be 0–255 and the part after / must be 0–32.'
  return ''
}

export function validateProposal(values) {
  const required = (value, label) => (String(value).trim() ? '' : `${label} is required.`)
  const mcc = String(values.mcc).trim()
  const mnc = String(values.mnc).trim()
  const dnn = String(values.dnn).trim()
  return {
    networkType: required(values.networkType, 'Network type'),
    core: required(values.core, 'Core network'),
    ran: required(values.ran, 'RAN simulator'),
    gnbs: validateCount(values.gnbs, 'gNBs'),
    ues: validateCount(values.ues, 'UEs'),
    mcc: MCC_PATTERN.test(mcc) ? '' : 'MCC must be exactly 3 digits, for example 001.',
    mnc: MNC_PATTERN.test(mnc) ? '' : 'MNC must be 2 or 3 digits, for example 01.',
    tac: validateCount(values.tac, 'TAC'),
    dnn: !dnn
      ? 'DNN is required.'
      : DNN_PATTERN.test(dnn)
        ? ''
        : 'DNN can only use letters, numbers, dots and hyphens.',
    sst: validateCount(values.sst, 'Slice SST', 255),
    subnet: validateSubnet(values.subnet),
  }
}

export const NETWORK_NAME_MAX_LENGTH = 60
export const NETWORK_DESCRIPTION_MAX_LENGTH = 300

export function validateNetwork({ name, description }) {
  const trimmed = name.trim()
  return {
    name: !trimmed
      ? 'Network name is required.'
      : trimmed.length > NETWORK_NAME_MAX_LENGTH
        ? `Name must be ${NETWORK_NAME_MAX_LENGTH} characters or fewer.`
        : '',
    description:
      description.length > NETWORK_DESCRIPTION_MAX_LENGTH
        ? `Description must be ${NETWORK_DESCRIPTION_MAX_LENGTH} characters or fewer.`
        : '',
  }
}
