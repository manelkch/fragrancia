import { useEffect, useState } from 'react'
import { api, graphql } from '../api/client'
import Login from '../components/Login'
import { CATEGORIES, ORDER_STATUS, dateTime, euros } from '../format'

// Mini-boutique des clients (exigence du 13/12) : le catalogue se consulte SANS compte (lecture publique du
// Catalogue) ; commander demande de se connecter avec un compte client (rôle customer) ; « Mes commandes » ne montre
// que les commandes de ce client (contrôlé par le service Commandes, pas par l'écran).
const PRODUCTS = `
  query Shop($search: String, $category: String) {
    products(search: $search, category: $category, status: active, limit: 24) {
      productId name category priceCents brand accords
    }
  }
`

const newKey = () => (crypto.randomUUID ? crypto.randomUUID() : `cmd-${Date.now()}-${Math.random()}`)
// Une visite = une session de navigation (volet 4). Lettres, chiffres et tirets seulement (règle de l'API).
const newSession = () => `web-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`

export default function Shop({ user, onLogin, onLogout, onLeave }) {
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [products, setProducts] = useState(null)
  const [cart, setCart] = useState({}) // { productId: { product, quantity } }
  const [orderKey, setOrderKey] = useState(newKey) // même clé tant que la commande n'est pas confirmée
  const [askLogin, setAskLogin] = useState(false)
  const [result, setResult] = useState(null)
  const [myOrders, setMyOrders] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [sessionId, setSessionId] = useState(newSession)
  const [opened, setOpened] = useState(null) // produit dont on affiche le détail

  // Clics envoyés au service Commandes, qui les publie dans Kafka (topic cart-events) : Spark en déduit les paniers
  // abandonnés. Le suivi ne doit jamais gêner l'achat : une erreur ici est ignorée.
  function track(eventType, product, quantity) {
    const body = { event_type: eventType, session_id: sessionId }
    if (product) Object.assign(body, { product_id: product.productId, quantity })
    api.post('/v1/navigation/events', body).catch(() => {})
  }

  function view(product) {
    const open = opened !== product.productId
    setOpened(open ? product.productId : null)
    if (open) track('PRODUCT_VIEWED', product, 1)
  }

  useEffect(() => {
    const timer = setTimeout(() => {
      graphql(PRODUCTS, { search: search.trim() || null, category: category || null })
        .then((d) => setProducts(d.products)).catch((err) => setError(err.message))
    }, 300)
    return () => clearTimeout(timer)
  }, [search, category])

  const loadMyOrders = () => api.get('/v1/orders?limit=20').then(setMyOrders).catch((err) => setError(err.message))
  useEffect(() => { if (user) loadMyOrders() }, [user])

  const lines = Object.values(cart)
  const total = lines.reduce((sum, l) => sum + l.product.priceCents * l.quantity, 0)

  function add(product) {
    setResult(null)
    track('CART_ITEM_ADDED', product, 1)
    setCart((c) => ({ ...c, [product.productId]: { product, quantity: (c[product.productId]?.quantity ?? 0) + 1 } }))
  }

  function change(productId, delta) {
    if (delta > 0) track('CART_ITEM_ADDED', cart[productId]?.product, delta)
    setCart((c) => {
      const quantity = (c[productId]?.quantity ?? 0) + delta
      const next = { ...c }
      if (quantity <= 0) delete next[productId]
      else next[productId] = { ...c[productId], quantity }
      return next
    })
  }

  async function checkout() {
    if (!user) { setAskLogin(true); return } // commander exige d'être identifié
    setBusy(true); setError('')
    try {
      const items = lines.map((l) => ({ product_id: l.product.productId, quantity: l.quantity }))
      // Pas de customer_id : le service Commandes le déduit du jeton du client.
      const order = await api.post('/v1/orders', { items }, { 'Idempotency-Key': orderKey })
      setResult(order)
      if (order.status === 'PAID') {
        setCart({})
        track('CHECKOUT_COMPLETED') // panier transformé en commande : la session n'est pas abandonnée
        setSessionId(newSession()) // la visite suivante repart de zéro
      }
      setOrderKey(newKey()) // commande traitée : la prochaine aura une nouvelle clé
      loadMyOrders()
    } catch (err) {
      setError(err.message) // la clé est gardée : réessayer ne créera pas de doublon
    } finally {
      setBusy(false)
    }
  }

  if (askLogin && !user) {
    return (
      <div className="shop">
        <Login title="Identifiez-vous pour commander (compte client)."
               onLogin={(u) => { onLogin(u); setAskLogin(false) }} onCancel={() => setAskLogin(false)} />
      </div>
    )
  }

  return (
    <div className="shop">
      <header className="shop-top">
        <div className="brand">Fragrancia</div>
        <div className="row">
          {user
            ? <><span className="sub">{user.email}</span><button className="btn sm" onClick={onLogout}>Déconnexion</button></>
            : <><button className="btn sm" onClick={() => setAskLogin(true)}>Se connecter</button>
                <button className="btn sm" onClick={onLeave}>Espace équipe</button></>}
        </div>
      </header>

      <main className="main">
        <div>
          <h1 className="title">La boutique</h1>
          <div className="sub">Parfums neufs, testeurs, coffrets et décants — catalogue consultable sans compte.</div>
        </div>
        {error && <div className="note">{error}</div>}

        <div className="grid two">
          <div className="card catalog">
            <div className="row tools" style={{ marginBottom: 14 }}>
              <input type="search" placeholder="Rechercher un parfum" value={search}
                     onChange={(e) => setSearch(e.target.value)} aria-label="Rechercher un parfum" />
              <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Catégorie">
                <option value="">Toutes catégories</option>
                {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
              </select>
            </div>
            {products === null && <p className="sub">Chargement…</p>}
            {products && (
              <div className="pgrid">
                {products.map((p) => (
                  <div key={p.productId} className="prod">
                    <h3>
                      <button type="button" onClick={() => view(p)} aria-expanded={opened === p.productId}
                              title="Voir toutes les notes"
                              style={{ all: 'unset', cursor: 'pointer' }}>{p.name}</button>
                    </h3>
                    <div className="c">{p.brand ? `${p.brand} · ` : ''}{p.category}</div>
                    {p.accords?.length > 0 && (
                      <div className="c">
                        {(opened === p.productId ? p.accords : p.accords.slice(0, 3)).join(', ')}
                      </div>
                    )}
                    <div className="pr">
                      <span className="mono"><b>{euros(p.priceCents)}</b></span>
                      <button className="btn sm pri" onClick={() => add(p)}>Ajouter</button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="grid" style={{ alignContent: 'start' }}>
            <div className="card">
              <h2>Mon panier</h2>
              {lines.length === 0 && <p className="sub">Votre panier est vide.</p>}
              {lines.map((l) => (
                <div key={l.product.productId} className="row space" style={{ marginBottom: 8 }}>
                  <span>{l.product.name}</span>
                  <span className="row" style={{ gap: 6 }}>
                    <button className="btn sm" onClick={() => change(l.product.productId, -1)}>−</button>
                    <span className="mono">{l.quantity}</span>
                    <button className="btn sm" onClick={() => change(l.product.productId, 1)}>+</button>
                    <span className="mono">{euros(l.product.priceCents * l.quantity)}</span>
                  </span>
                </div>
              ))}
              {lines.length > 0 && (
                <>
                  <p className="row space"><b>Total indicatif</b><b className="mono">{euros(total)}</b></p>
                  <button className="btn pri" style={{ width: '100%' }} disabled={busy} onClick={checkout}>
                    {busy ? 'Commande en cours…' : user ? 'Commander' : 'Se connecter pour commander'}
                  </button>
                  <p className="sub">Le prix final est celui du catalogue au moment de la commande.</p>
                </>
              )}
              {result && (
                <div className="note" style={{ marginTop: 10 }}>
                  Commande #{result.id} : <b>{ORDER_STATUS[result.status]?.label ?? result.status}</b>
                  {' '}({euros(result.total_cents)}).
                  {result.status === 'PAYMENT_FAILED' && ' Paiement refusé : le stock réservé a été rendu.'}
                  {result.status === 'CANCELLED' && ' Stock insuffisant : rien n’a été réservé.'}
                </div>
              )}
            </div>

            {user && (
              <div className="card">
                <h2>Mes commandes</h2>
                {myOrders === null && <p className="sub">Chargement…</p>}
                {myOrders && myOrders.length === 0 && <p className="sub">Aucune commande pour l’instant.</p>}
                {myOrders && myOrders.length > 0 && (
                  <table className="tbl">
                    <thead><tr><th>N°</th><th>Date</th><th>Montant</th><th>Statut</th></tr></thead>
                    <tbody>
                      {myOrders.map((o) => {
                        const s = ORDER_STATUS[o.status] ?? { label: o.status, tone: 'grey' }
                        return (
                          <tr key={o.id}>
                            <td className="mono">#{o.id}</td>
                            <td>{dateTime(o.created_at)}</td>
                            <td className="mono">{euros(o.total_cents)}</td>
                            <td><span className={`pill p-${s.tone}`}>{s.label}</span></td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                )}
              </div>
            )}
          </div>
        </div>
      </main>
    </div>
  )
}
