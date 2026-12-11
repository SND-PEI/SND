import { useState } from 'react'
import { authRequest } from '../../utils/session.js'
import { useNavigate } from 'react-router-dom'
import AuthLayout, { FormField, SubmitButton } from './AuthLayout.jsx'
import { useForm } from '../../utils/useForm.js'
import { MIN_PASSWORD_LENGTH, validateSignup } from '../../utils/validation.js'

function SignupPage() {
  const navigate = useNavigate()
  const { fieldProps, handleSubmit } = useForm(
    { name: '', email: '', password: '', confirm: '' },
    validateSignup,
  )

  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function onValid({ email, password }) {
    setBusy(true)
    setError('')
    try {
      await authRequest('register', { email, password })
      navigate('/login')
    } catch (reason) {
      setError(reason.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      heading="Create your account"
      subheading="A simpler way to explore and plan 5G networks."
    >
      <form className="auth-form" onSubmit={handleSubmit(onValid)} noValidate>
        <FormField
          label="Full name"
          placeholder="Alex Morgan"
          autoComplete="name"
          {...fieldProps('name')}
        />
        <FormField
          label="Email address"
          type="email"
          placeholder="you@example.com"
          autoComplete="email"
          {...fieldProps('email')}
        />
        <FormField
          label="Password"
          type="password"
          hint={`At least ${MIN_PASSWORD_LENGTH} characters.`}
          placeholder="Create a password"
          autoComplete="new-password"
          {...fieldProps('password')}
        />
        <FormField
          label="Confirm password"
          type="password"
          placeholder="Re-enter your password"
          autoComplete="new-password"
          showToggle={false}
          {...fieldProps('confirm')}
        />
        {error && <p role="alert">{error}</p>}
        <SubmitButton disabled={busy}>{busy ? 'Creating account…' : 'Create Account'}</SubmitButton>
      </form>
    </AuthLayout>
  )
}

export default SignupPage
