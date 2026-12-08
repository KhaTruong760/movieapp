import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { authService } from '../services/auth';
import TurnstileWidget from '../components/TurnstileWidget';

function Register() {
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  // Token from the CAPTCHA widget. Empty until the visitor passes the check.
  const [captchaToken, setCaptchaToken] = useState('');
  // Changing this number tells the widget to reset and issue a new token.
  const [captchaResetKey, setCaptchaResetKey] = useState(0);
  const navigate = useNavigate();
  const navLogin = () => {
    navigate('/login');
  }

  const handleCaptchaVerify = (token) => {
    setCaptchaToken(token);
  };

  const handleCaptchaExpire = () => {
    setCaptchaToken('');
  };

  const handleCaptchaError = () => {
    setCaptchaToken('');
    setError('Could not load the security check. Please refresh the page.');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');

    if (!captchaToken) {
      setError('Please complete the security check.');
      return;
    }

    try {
      await authService.register(username, email, password, captchaToken);
      navigate('/login');
    } catch (err) {
      setError(err.error || 'Registration failed. Please try again.');
      // The token was used up by this attempt, so get a new one for the next try.
      setCaptchaToken('');
      setCaptchaResetKey(captchaResetKey + 1);
    }
  };

  return (
    <div className="min-h-screen bg-bg flex items-center justify-center px-4">
      <div className="w-full max-w-md bg-surface border border-border rounded-xl shadow-xl p-8">
        <h2 className="text-2xl font-semibold text-center mb-6 text-text">Create your account</h2>

        {error && (
          <div className="mb-4 text-sm text-danger bg-danger/10 border border-danger/30 px-3 py-2 rounded">
            {error}
          </div>
        )}

        <form className="space-y-4" onSubmit={handleSubmit}>
          <input
            type="text"
            className="w-full p-3 rounded bg-surface-2 border border-border text-text placeholder-muted focus:outline-none focus:border-accent"
            placeholder="Username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
          />
          <input
            type="email"
            className="w-full p-3 rounded bg-surface-2 border border-border text-text placeholder-muted focus:outline-none focus:border-accent"
            placeholder="Email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
          <input
            type="password"
            className="w-full p-3 rounded bg-surface-2 border border-border text-text placeholder-muted focus:outline-none focus:border-accent"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          <TurnstileWidget
            onVerify={handleCaptchaVerify}
            onExpire={handleCaptchaExpire}
            onError={handleCaptchaError}
            resetKey={captchaResetKey}
          />
          <button
            type="submit"
            disabled={!captchaToken}
            className="w-full p-3 bg-accent text-bg rounded-full text-base font-semibold hover:bg-accent-hover transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
          >
            Register
          </button>
        </form>

        <p className="text-center text-muted text-sm mt-6">
          Already have an account?{' '}
          <button type="button" className="text-accent hover:underline" onClick={navLogin}>
            Sign in
          </button>
        </p>
      </div>
    </div>
  );
}

export default Register;
