import { useEffect, useState } from 'react'
import { setToken, whenUnauthorized } from './api/client'
import Login from './components/Login'
import Shop from './shop/Shop'
import Access from './tabs/Access'
import Advisor from './tabs/Advisor'
import Catalog from './tabs/Catalog'
import Logistics from './tabs/Logistics'
import Observability from './tabs/Observability'
import Orders from './tabs/Orders'
import Overview from './tabs/Overview'
import { TABS, allowedTabs, isCustomer } from './tabs/tabs'

// Contenu de chaque onglet.
const CONTENT = { overview: Overview, orders: Orders, catalog: Catalog, logistics: Logistics, observability: Observability, advisor: Advisor, access: Access }

export default function App() {
  const [user, setUser] = useState(null) // { id, email, roles } une fois connecté
  const [tab, setTab] = useState('overview')
  const [shopping, setShopping] = useState(false) // boutique ouverte sans compte

  function logout() {
    setToken(null)
    setUser(null)
    setShopping(false) // retour à la page de connexion (la boutique se rouvre d'un clic)
  }

  // Si une API répond 401 (jeton expiré après 15 min), on revient à la page de connexion.
  useEffect(() => whenUnauthorized(logout), [])

  // Clients (exigence du 13/12) : la boutique, consultable sans compte ; un client connecté y reste.
  if ((!user && shopping) || (user && isCustomer(user.roles))) {
    return <Shop user={user} onLogin={setUser} onLogout={() => { logout(); setShopping(true) }}
                 onLeave={() => setShopping(false)} />
  }

  if (!user) {
    return <Login onLogin={(u) => { setUser(u); setTab('overview') }} onBrowse={() => setShopping(true)} />
  }

  const allowed = allowedTabs(user.roles)
  if (allowed.length === 0) {
    return (
      <div className="card login">
        <p>Ce compte ({user.roles.join(', ')}) n’a accès à aucun onglet : c’est un compte technique.</p>
        <button className="btn" onClick={logout}>Déconnexion</button>
      </div>
    )
  }
  const current = TABS.find((t) => t.id === (allowed.includes(tab) ? tab : allowed[0]))
  const Content = CONTENT[current.id]

  return (
    <div className="app">
      <aside className="side">
        <div className="brand">Fragrancia</div>
        <nav className="nav" aria-label="Onglets">
          {TABS.map((t) => {
            const ok = allowed.includes(t.id)
            return (
              <button key={t.id} className={t.id === current.id ? 'on' : ''} disabled={!ok}
                      onClick={() => setTab(t.id)} style={ok ? undefined : { opacity: 0.45, cursor: 'not-allowed' }}>
                {t.label}{!ok && <span className="lock">403</span>}
              </button>
            )
          })}
        </nav>
        <div className="side-foot">Plateforme Data<br />Projet Fragrancia</div>
      </aside>

      <main className="main">
        <div className="top">
          <div>
            <h1 className="title">{current.title}</h1>
            <div className="sub">{current.sub}</div>
          </div>
          <div className="who">
            <span className="sub">{user.email} · <b>{user.roles.join(', ')}</b></span>
            <button className="btn sm" onClick={logout}>Déconnexion</button>
          </div>
        </div>
        {Content
          ? <Content user={user} />
          : <div className="card">Onglet « {current.label} » : bientôt branché sur les vraies API.</div>}
      </main>
    </div>
  )
}
