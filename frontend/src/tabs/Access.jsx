import { useEffect, useState } from 'react'
import { api } from '../api/client'

// Matrice des droits : c'est la règle du projet (consignes), pas une donnée de la base.
// Ordre des colonnes : admin, catalog_manager, analyst, logistics, service_account.
const ROLES = ['admin', 'catalog_manager', 'analyst', 'logistics', 'service_account']
const MATRIX = [
  ['Lire les commandes (GET /v1/orders)', '10111'],
  ['Créer une commande (POST /v1/orders)', '10001'],
  ['Lire le catalogue (GraphQL)', '11111'],
  ['Créer / modifier / archiver / supprimer un produit', '11000'],
  ['Lire les entrepôts (GET /v1/warehouses)', '10110'],
  ['Modifier le stock (PUT /v1/inventory/{id})', '10011'],
  ['Vue d’ensemble (GET /v1/dashboard/summary)', '11110'],
  ['Gérer utilisateurs et rôles (/v1/admin)', '10000'],
]

// Onglet Accès & rôles (admin) : utilisateurs réels lus avec GET /v1/admin/users (service Auth).
export default function Access() {
  const [users, setUsers] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.get('/v1/admin/users').then(setUsers).catch((err) => setError(err.message))
  }, [])

  return (
    <div className="grid two">
      <div className="card">
        <h2>Matrice des droits</h2>
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr><th>Action</th>{ROLES.map((r) => <th key={r} style={{ textAlign: 'center' }}>{r.replace('_', ' ')}</th>)}</tr>
            </thead>
            <tbody>
              {MATRIX.map(([action, rights]) => (
                <tr key={action}>
                  <td>{action}</td>
                  {[...rights].map((right, i) => (
                    <td key={ROLES[i]} style={{ textAlign: 'center' }}>
                      {right === '1' ? <span className="pill p-ok">oui</span> : <span style={{ color: 'var(--mut)' }}>—</span>}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="sub">
          Vérifiée par chaque service (<span className="mono">require_roles</span>) : 401 sans jeton, 403 si le rôle ne suffit pas.
          <span className="mono"> service_account</span> sert aux appels entre services, pas à se connecter à l’application.
        </p>
      </div>

      <div className="card" style={{ alignSelf: 'start' }}>
        <h2>Utilisateurs (auth.users)</h2>
        {error && <div className="note">{error}</div>}
        {!error && users === null && <p className="sub">Chargement…</p>}
        {users && (
          <div className="scroll">
            <table className="tbl">
              <thead><tr><th>Email</th><th>Rôles</th><th>Actif</th></tr></thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id}>
                    <td className="mono">{u.email}</td>
                    <td>{u.roles.map((r) => <span key={r} className="pill p-info" style={{ marginRight: 4 }}>{r}</span>)}</td>
                    <td>{u.is_active ? <span className="pill p-ok">oui</span> : <span className="pill p-grey">non</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="sub">Les mots de passe sont hachés (bcrypt) et ne sortent jamais de l’API.</p>
      </div>
    </div>
  )
}
