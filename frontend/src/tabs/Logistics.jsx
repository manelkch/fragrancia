import { useEffect, useState } from 'react'
import { api } from '../api/client'

const SATURATION_PCT = 90 // consignes : alerte au-dessus de 90 % de remplissage
const REFRESH_MS = 10000 // le lake recalcule en continu : l'écran suit sans recharger la page

// Onglet Logistique : taux de remplissage des entrepôts.
// Source principale : le Data Lake (volets 2 et 4), via GET /v1/dashboard/warehouses : stock arrivé par Kafka,
// rangé dans le lake, taux et alerte calculés par Spark. Le front ne recalcule pas la règle des 90 %.
// Si le lake ne répond pas (503), repli sur GET /v1/warehouses (service Stock, PostgreSQL), signalé à l'écran.
async function loadWarehouses() {
  try {
    const lake = await api.get('/v1/dashboard/warehouses')
    return {
      source: 'lake',
      computedAt: lake.computed_at,
      rows: lake.warehouses.map((w) => ({
        id: w.warehouse_id,
        name: w.name,
        rate: w.fill_rate_pct,
        units: w.units_in_stock,
        capacity: w.capacity_units,
        alert: w.alert,
        events: w.events_applied ?? 0,
      })),
    }
  } catch (err) {
    if (err.status !== 503) throw err // 401, 403… : vraie erreur, pas de repli
    const stock = await api.get('/v1/warehouses')
    return {
      source: 'stock',
      rows: stock.map((w) => ({
        id: w.id,
        name: w.name,
        rate: w.fill_rate_pct,
        units: w.stock_units,
        capacity: w.capacity_units,
        alert: w.fill_rate_pct > SATURATION_PCT, // repli seulement : même règle que le lake
      })),
    }
  }
}

function time(iso) {
  return new Date(iso).toLocaleTimeString('fr-FR')
}

export default function Logistics({ user }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    const refresh = () =>
      loadWarehouses()
        .then((d) => { setData(d); setError('') })
        .catch((err) => setError(err.message))
    refresh()
    const timer = setInterval(refresh, REFRESH_MS)
    return () => clearInterval(timer)
  }, [])

  const canEditStock = user.roles.some((r) => ['admin', 'logistics'].includes(r))
  const events = data?.source === 'lake' ? data.rows.reduce((sum, w) => sum + w.events, 0) : 0

  return (
    <div className="card">
      <h2>Entrepôts — taux de remplissage (stock ÷ capacité)</h2>
      {error && <div className="note">{error}</div>}
      {!error && data === null && <p className="sub">Chargement…</p>}

      {data?.source === 'lake' && (
        <p className="sub">
          Source : <b>Data Lake</b> (consumption.warehouse_fill_rate_live), calculé à {time(data.computedAt)} ·{' '}
          {events.toLocaleString('fr-FR')} mouvement{events > 1 ? 's' : ''} de stock reçu{events > 1 ? 's' : ''} par
          Kafka depuis le dernier batch
        </p>
      )}
      {data?.source === 'stock' && (
        <div className="note">
          Data Lake indisponible : chiffres du service Stock (PostgreSQL), calculés avec la même règle.
        </div>
      )}

      {data && (
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr><th>Entrepôt</th><th>Remplissage</th><th></th><th>Unités / capacité</th><th>Statut</th></tr>
            </thead>
            <tbody>
              {data.rows.map((w) => {
                const color = w.alert ? 'var(--warn)' : 'var(--ok)'
                return (
                  <tr key={w.id}>
                    <td><b>{w.name}</b></td>
                    <td style={{ minWidth: 140 }}>
                      <div className="track">
                        <div className="fill" style={{ width: `${Math.min(w.rate, 100)}%`, background: color }} />
                      </div>
                    </td>
                    <td className="mono">{w.rate.toLocaleString('fr-FR')} %</td>
                    <td className="mono">{w.units.toLocaleString('fr-FR')} / {w.capacity.toLocaleString('fr-FR')}</td>
                    <td>
                      <span className={`pill ${w.alert ? 'p-warn' : 'p-ok'}`}>
                        {w.alert ? 'Saturation proche' : 'Nominal'}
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
        Alerte au-dessus de {SATURATION_PCT} %. Actualisé toutes les {REFRESH_MS / 1000} s.{' '}
        {canEditStock ? 'Votre rôle peut modifier le stock.' : 'Votre rôle ne peut pas modifier le stock.'}
      </p>
    </div>
  )
}
