import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { ORDER_STATUS, dateTime, euros } from '../format'

// Onglet Commandes : les commandes récentes, lues avec GET /v1/orders (service Commandes, via la gateway).
export default function Orders() {
  const [orders, setOrders] = useState(null) // null = pas encore chargé
  const [error, setError] = useState('')
  const [status, setStatus] = useState('') // '' = tous les statuts

  function load() {
    setError('')
    let url = '/v1/orders?limit=20'
    if (status) url += `&status=${status}`
    api.get(url)
      .then(setOrders)
      .catch((err) => setError(err.message))
  }

  // Au premier affichage de l'onglet, puis à chaque changement de statut : on charge les commandes.
  useEffect(load, [status])

  return (
    <div className="card">
      <div className="row space" style={{ marginBottom: 10 }}>
        <h2 style={{ margin: 0 }}>Commandes récentes</h2>
        <button className="btn sm" onClick={load}>Rafraîchir</button>
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Statut">
          <option value="">Tous les statuts</option>
          {Object.entries(ORDER_STATUS).map(([code, s]) => (
            <option key={code} value={code}>{s.label}</option>
          ))}
        </select>
      </div>

      {error && <div className="note">{error}</div>}
      {!error && orders === null && <p className="sub">Chargement…</p>}

      {orders && (
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr><th>Référence</th><th>Client</th><th>Montant</th><th>Statut</th><th>Date</th></tr>
            </thead>
            <tbody>
              {orders.map((o) => {
                const status = ORDER_STATUS[o.status] ?? { label: o.status, tone: 'grey' }
                return (
                  <tr key={o.id}>
                    <td className="mono">#{o.id}</td>
                    <td><b>{o.customer_name}</b></td>
                    <td className="mono">{euros(o.total_cents)}</td>
                    <td><span className={`pill p-${status.tone}`}>{status.label}</span></td>
                    <td style={{ color: 'var(--mut)' }}>{dateTime(o.created_at)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {orders.length === 0 && <p className="sub">Aucune commande.</p>}
        </div>
      )}

      <p className="sub">Lecture : admin, analyst, logistics. Création d’une commande : admin ou compte de service seulement.</p>
    </div>
  )
}
