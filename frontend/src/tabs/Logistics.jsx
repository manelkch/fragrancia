import { useEffect, useState } from 'react'
import { api } from '../api/client'

const SATURATION_PCT = 90 // consignes : alerte au-dessus de 90 % de remplissage

// Onglet Logistique : taux de remplissage des entrepôts, lu avec GET /v1/warehouses (service Stock).
// Plus tard, ce chiffre pourra venir du Data Lake (volets 2 et 4) ; l'affichage restera le même.
export default function Logistics({ user }) {
  const [warehouses, setWarehouses] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.get('/v1/warehouses').then(setWarehouses).catch((err) => setError(err.message))
  }, [])

  const canEditStock = user.roles.some((r) => ['admin', 'logistics'].includes(r))

  return (
    <div className="card">
      <h2>Entrepôts — taux de remplissage (stock ÷ capacité)</h2>
      {error && <div className="note">{error}</div>}
      {!error && warehouses === null && <p className="sub">Chargement…</p>}

      {warehouses && (
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr><th>Entrepôt</th><th>Remplissage</th><th></th><th>Unités / capacité</th><th>Statut</th></tr>
            </thead>
            <tbody>
              {warehouses.map((w) => {
                const saturated = w.fill_rate_pct > SATURATION_PCT
                const color = saturated ? 'var(--warn)' : 'var(--ok)'
                return (
                  <tr key={w.id}>
                    <td><b>{w.name}</b></td>
                    <td style={{ minWidth: 140 }}>
                      <div className="track">
                        <div className="fill" style={{ width: `${Math.min(w.fill_rate_pct, 100)}%`, background: color }} />
                      </div>
                    </td>
                    <td className="mono">{w.fill_rate_pct.toLocaleString('fr-FR')} %</td>
                    <td className="mono">{w.stock_units.toLocaleString('fr-FR')} / {w.capacity_units.toLocaleString('fr-FR')}</td>
                    <td>
                      <span className={`pill ${saturated ? 'p-warn' : 'p-ok'}`}>
                        {saturated ? 'Saturation proche' : 'Nominal'}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      <p className="sub">
        Alerte au-dessus de {SATURATION_PCT} %.{' '}
        {canEditStock ? 'Votre rôle peut modifier le stock.' : 'Votre rôle ne peut pas modifier le stock.'}
      </p>
    </div>
  )
}
