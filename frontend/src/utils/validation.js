export const MIN_PASSWORD_LENGTH = 12
export const MAX_PASSWORD_LENGTH = 128

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function validateEmail(email) {
  const value = email.trim()
  if (!value) return 'Email is required.'
  if (!EMAIL_PATTERN.test(value)) return 'Enter a valid email address.'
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

export function validateSignup({ email, password, confirm }) {
  return {
    email: validateEmail(email),
    password: validateNewPassword(password),
    confirm: !confirm
      ? 'Please confirm your password.'
      : confirm !== password
        ? 'Passwords do not match.'
        : '',
  }
}
