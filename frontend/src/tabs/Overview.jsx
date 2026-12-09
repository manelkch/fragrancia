import { useEffect, useState } from 'react'
import { api, graphql } from '../api/client'
import { euros } from '../format'

const isoDay = (date) => date.toISOString().slice(0, 10) // "AAAA-MM-JJ" (UTC, comme l'API)
const previousDay = (day) => isoDay(new Date(new Date(`${day}T12:00:00Z`).getTime() - 86400000))
const summary = (day) => api.get(`/v1/dashboard/summary?day=${day}`)

// Noms des produits en tension : UNE seule requête GraphQL grâce aux alias (p73: product(productId: 73) {...}).
async function productNames(ids) {
  if (ids.length === 0) return {}
  const fields = ids.map((id) => `p${id}: product(productId: ${Number(id)}) { name }`).join('\n')
  const data = await graphql(`query { ${fields} }`)
  return Object.fromEntries(ids.map((id) => [id, data[`p${id}`]?.name ?? `Produit #${id}`]))
}

// Évolution par rapport à hier : "+8 %", "−3 %", "stable", ou rien si hier vaut 0.
function trend(today, yesterday) {
  if (!yesterday) return { text: today ? 'nouveau par rapport à hier' : 'aucune vente hier', color: 'var(--mut)' }
  const change = Math.round(((today - yesterday) / yesterday) * 100)
  if (change === 0) return { text: 'stable vs hier', color: 'var(--mut)' }
  return { text: `${change > 0 ? '+' : '−'}${Math.abs(change)} % vs hier`, color: change > 0 ? 'var(--ok)' : 'var(--bad)' }
}

// Onglet Vue d'ensemble : chiffres du jour (GET /v1/dashboard/summary), rafraîchis toutes les 15 s.
export default function Overview() {
  const [day, setDay] = useState(isoDay(new Date()))
  const [data, setData] = useState(null) // { today, yesterday, names }
  const [error, setError] = useState('')
  const [selected, setSelected] = useState('orders')

  useEffect(() => {
    const refresh = async () => {
      try {
        const [today, yesterday] = await Promise.all([summary(day), summary(previousDay(day))])
        const names = await productNames((today.stock?.low_stock ?? []).map((p) => p.product_id)).catch(() => ({}))
        setData({ today, yesterday, names })
        setError('')
      } catch (err) {
        setError(err.message)
      }
    }
    refresh()
    const timer = setInterval(refresh, 15000)
    return () => clearInterval(timer)
  }, [day])

  if (error) return <div className="note">{error}</div>
  if (!data) return <p className="sub">Chargement…</p>

  const { today, yesterday, names } = data
  const stock = today.stock
  const kpis = [
    { id: 'orders', label: 'Commandes du jour', value: today.orders_count.toLocaleString('fr-FR'),
      trend: trend(today.orders_count, yesterday.orders_count),
      detail: `Toutes les commandes passées ce jour-là, dont ${today.payment_failed_count} en échec de paiement (service Commandes).` },
    { id: 'revenue', label: "Chiffre d'affaires du jour", value: euros(today.revenue_cents),
      trend: trend(today.revenue_cents, yesterday.revenue_cents),
      detail: 'Somme des commandes payées (payées, en préparation, expédiées, livrées).' },
    { id: 'basket', label: 'Panier moyen', value: euros(today.average_basket_cents),
      trend: trend(today.average_basket_cents, yesterday.average_basket_cents),
      detail: "Chiffre d'affaires ÷ nombre de commandes payées." },
    { id: 'stockout', label: 'Taux de rupture de stock',
      value: stock ? `${stock.out_of_stock_rate_pct.toLocaleString('fr-FR')} %` : '—',
      trend: stock ? { text: `${stock.out_of_stock_count} produits à 0 sur ${stock.total_products}`, color: 'var(--warn)' }
                   : { text: 'Stock indisponible', color: 'var(--bad)' },
      detail: 'Lu avec l’API du service Stock (produits à 0 ÷ produits suivis).' },
  ]
  const current = kpis.find((k) => k.id === selected)
  const maxHour = Math.max(1, ...today.orders_by_hour.map((h) => h.count))
  const peak = today.orders_by_hour.reduce((a, b) => (b.count > a.count ? b : a))

  return (
    <>
      <div className="row space">
        <label className="row sub" style={{ gap: 8 }}>
          Jour affiché :
          <input type="date" value={day} max={isoDay(new Date())} onChange={(e) => e.target.value && setDay(e.target.value)}
                 style={{ border: '1px solid var(--line)', borderRadius: 8, padding: '6px 10px', background: '#fff' }} />
        </label>
        <span className="live"><i></i>Rafraîchi toutes les 15 s</span>
      </div>

      <div className="grid kpis">
        {kpis.map((k) => (
          <button key={k.id} className={`kpi ${selected === k.id ? 'sel' : ''}`} onClick={() => setSelected(k.id)}>
            <span className="l">{k.label}</span>
            <span className="v">{k.value}</span>
            <span className="d" style={{ color: k.trend.color }}>{k.trend.text}</span>
          </button>
        ))}
      </div>
      <div className="detail" aria-live="polite"><b>{current.label}</b> — {current.detail}</div>

      <div className="grid two">
        <div className="grid" style={{ alignContent: 'start' }}>
          <div className="card">
            <h2>Commandes par heure (UTC)</h2>
            <div className="bars">
              {today.orders_by_hour.map((h) => (
                <div key={h.hour} className={`bar ${h.count > 0 && h.hour === peak.hour ? 'peak' : ''}`} title={`${h.count} commande(s)`}>
                  <b style={{ height: `${(h.count / maxHour) * 100}px` }}></b>{h.hour % 3 === 0 ? `${h.hour}h` : ''}
                </div>
              ))}
            </div>
          </div>
          <div className="card">
            <h2>Produits en tension de stock</h2>
            {!stock && <div className="note">Le service Stock ne répond pas : liste indisponible.</div>}
            {stock && (
              <div className="scroll">
                <table className="tbl">
                  <thead><tr><th>Produit</th><th>Stock restant</th><th>Statut</th></tr></thead>
                  <tbody>
                    {stock.low_stock.map((p) => {
                      const [tone, label] = p.quantity === 0 ? ['p-bad', 'Rupture'] : p.quantity <= 2 ? ['p-warn', 'Critique'] : ['p-grey', 'Attention']
                      return (
                        <tr key={p.product_id}>
                          <td><b>{names[p.product_id] ?? `Produit #${p.product_id}`}</b> <span className="mono sub">#{p.product_id}</span></td>
                          <td className="mono">{p.quantity}</td>
                          <td><span className={`pill ${tone}`}>{label}</span></td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
        <div className="card" style={{ alignSelf: 'start' }}>
          <h2>Alertes temps réel</h2>
          <div className="note">
            En attente du volet 4 (Kafka + Spark Streaming) : rupture de stock proche, échec de paiement, pic de
            commandes et panier abandonné apparaîtront ici en direct.
          </div>
        </div>
      </div>
    </>
  )
}
