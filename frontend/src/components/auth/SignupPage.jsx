import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import AuthLayout, { FormField, SubmitButton } from './AuthLayout.jsx'
import { useForm } from '../../utils/useForm.js'
import { MIN_PASSWORD_LENGTH, validateSignup } from '../../utils/validation.js'
import { registerUser } from '../../api/auth.js'

function SignupPage() {
  const navigate = useNavigate()
  const { fieldProps, handleSubmit } = useForm(
    {email: '', password: '', confirm: '' },
    validateSignup,
  )
  const [loading, setLoading] = useState(false)
  const [signupError, setSignupError] = useState('')

  async function onValid({ email, password }) {
    setLoading(true)
    setSignupError('')

    try {
      await registerUser(email, password)

      navigate('/login', { replace: true })
    } catch (error) {
      if (error.status === 409 || error.status === 400) {
        setSignupError('Unable to register. This email may already be in use.')
      } else if (error.status === 422) {
        setSignupError('Invalid email or password. Please check your input.')
      } else {
        setSignupError('Failed to register. Please try again.')
      }
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthLayout
      heading="Create your account"
      subheading="A simpler way to explore and plan 5G networks."
    >
      <form className="auth-form" onSubmit={handleSubmit(onValid)} noValidate>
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
        {signupError && (
          <p role="alert" className="field-error">
            {signupError}
          </p>
        )}
        <SubmitButton>
          {loading ? 'Creating account...' : 'Create account'}
        </SubmitButton>
      </form>
    </AuthLayout>
  )
}

export default SignupPage
