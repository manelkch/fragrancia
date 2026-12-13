import { useState } from 'react'
import { login } from '../api/client'

// Page de connexion : email + mot de passe -> jeton JWT (15 min) -> utilisateur connecté.
export default function Login({ onLogin, onBrowse, onCancel, title = 'Connectez-vous avec un compte de l’équipe.' }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function handleSubmit(event) {
    event.preventDefault() // sinon le navigateur recharge la page
    setError('')
    setLoading(true)
    try {
      const user = await login(email, password)
      onLogin(user)
    } catch (err) {
      setError(err.status === 429 ? 'Trop de tentatives : réessayez dans une minute.' : err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <form className="card login" onSubmit={handleSubmit}>
      <div className="brand" style={{ color: 'var(--ink)', padding: '0 0 4px' }}>Fragrancia</div>
      <p className="sub" style={{ margin: '0 0 16px' }}>{title}</p>
      <div className="f">
        <label htmlFor="email">Email</label>
        <input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)}
               autoComplete="username" required />
      </div>
      <div className="f">
        <label htmlFor="password">Mot de passe</label>
        <input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)}
               autoComplete="current-password" required />
      </div>
      {error && <div className="f"><div className="e">{error}</div></div>}
      <button className="btn pri" type="submit" disabled={loading} style={{ width: '100%' }}>
        {loading ? 'Connexion…' : 'Se connecter'}
      </button>
      {onBrowse && (
        <button type="button" className="btn" style={{ width: '100%', marginTop: 10 }} onClick={onBrowse}>
          Parcourir la boutique sans compte
        </button>
      )}
      {onCancel && (
        <button type="button" className="btn" style={{ width: '100%', marginTop: 10 }} onClick={onCancel}>
          Annuler
        </button>
      )}
    </form>
  )
}
