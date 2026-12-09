import { useEffect, useState } from 'react'
import { api } from '../api/client'

// Prometheus, lu à travers la gateway (route protégée par le JWT).
const PROM = '/v1/observability/prometheus/api/v1/query'

// Une requête PromQL -> { service: valeur }. Fenêtre d’1 min : la même que Grafana et que les alertes.
async function query(promql, label = 'service') {
  const res = await api.get(`${PROM}?query=${encodeURIComponent(promql)}`)
  return Object.fromEntries(res.data.result.map((r) => [r.metric[label], Number(r.value[1])]))
}

const SERVICES = [
  { id: 'gateway', name: 'API Gateway (Traefik)' },
  { id: 'orders', name: 'Service Commandes' },
  { id: 'inventory', name: 'Service Stock', dependency: 'Stock' },
  { id: 'payments', name: 'Service Paiement', dependency: 'Paiement' },
  { id: 'catalog', name: 'Service Catalogue', dependency: 'Catalogue' },
  { id: 'auth', name: 'Service Auth', dependency: 'Auth' },
]
const ERROR_LIMIT = 0.05 // même seuil que l'alerte TropDErreurs500 (plus de 5 % de 5xx)

async function loadHealth() {
  const [upServices, upGateway, rate, errors, p95, gatewayP95, circuits] = await Promise.all([
    query('up{job="services"}'),
    query('up{job="gateway"}', 'job'),
    query('sum by (service) (rate(http_requests_total[1m]))'),
    query('sum by (service) (rate(http_requests_total{status=~"5.."}[1m])) / sum by (service) (rate(http_requests_total[1m]))'),
    query('histogram_quantile(0.95, sum by (service, le) (rate(http_request_duration_seconds_bucket[1m])))'),
    query('histogram_quantile(0.95, sum by (le) (rate(traefik_entrypoint_request_duration_seconds_bucket{entrypoint="web"}[1m])))', 'job'),
    query('circuit_breaker_open', 'dependency'),
  ])
  return SERVICES.map((s) => {
    const gateway = s.id === 'gateway'
    const up = gateway ? upGateway.gateway : upServices[s.id]
    const errorRate = gateway ? undefined : errors[s.id]
    const circuitOpen = s.dependency && circuits[s.dependency] === 1
    let status = 'ok'
    if (up !== 1) status = 'down'
    else if (circuitOpen || errorRate > ERROR_LIMIT) status = 'degraded'
    return {
      ...s, status, circuitOpen, errorRate,
      p95: gateway ? Object.values(gatewayP95)[0] : p95[s.id],
      rate: gateway ? undefined : rate[s.id],
    }
  })
}

const STATUS = {
  ok: { label: 'OK', color: 'var(--ok)' },
  degraded: { label: 'Dégradé', color: 'var(--warn)' },
  down: { label: 'Arrêté', color: 'var(--bad)' },
}
const ms = (seconds) => (Number.isFinite(seconds) ? `${Math.round(seconds * 1000)} ms` : '—')
const pct = (ratio) => (Number.isFinite(ratio) ? `${(ratio * 100).toFixed(1).replace('.', ',')} %` : '—')
const perSecond = (value) => (Number.isFinite(value) ? `${value.toFixed(2).replace('.', ',')} req/s` : '—')

// Onglet Observabilité : santé de chaque service, rafraîchie toutes les 10 s.
export default function Observability() {
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')
  const [updatedAt, setUpdatedAt] = useState(null)

  useEffect(() => {
    const refresh = () => loadHealth()
      .then((r) => { setRows(r); setError(''); setUpdatedAt(new Date()) })
      .catch((err) => setError(err.message))
    refresh()
    const timer = setInterval(refresh, 10000)
    return () => clearInterval(timer) // on arrête de rafraîchir quand on quitte l'onglet
  }, [])

  return (
    <>
      <div className="card">
        <div className="row space" style={{ marginBottom: 10 }}>
          <h2 style={{ margin: 0 }}>Services & pipelines — santé en direct</h2>
          {updatedAt && <span className="live"><i></i>Mis à jour à {updatedAt.toLocaleTimeString('fr-FR')}</span>}
        </div>
        {error && <div className="note">{error}</div>}
        {!error && rows === null && <p className="sub">Chargement…</p>}
        {rows && (
          <div className="scroll">
            <table className="tbl">
              <thead>
                <tr><th>Service / pipeline</th><th>Latence p95</th><th>Erreurs 5xx</th><th>Débit</th><th>Statut</th></tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td><span className="dot" style={{ background: STATUS[r.status].color }}></span><b>{r.name}</b></td>
                    <td className="mono">{ms(r.p95)}</td>
                    <td className="mono">{pct(r.errorRate)}</td>
                    <td className="mono">{perSecond(r.rate)}</td>
                    <td style={{ fontWeight: 500, color: STATUS[r.status].color }}>
                      {STATUS[r.status].label}{r.circuitOpen && ' (circuit ouvert)'}
                    </td>
                  </tr>
                ))}
                <tr>
                  <td><span className="dot" style={{ background: 'var(--mut)' }}></span><b>Pipeline Kafka (temps réel)</b></td>
                  <td colSpan={4} className="sub">En attente du volet 4 : débit et retard (lag) affichés dès que le flux existe.</td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
        <p className="sub">
          Source : Prometheus, calculs sur la dernière minute (comme Grafana et les alertes), page rafraîchie toutes les 10 s. « Dégradé » = circuit ouvert dans Commandes ou plus de 5 % d’erreurs ;
          « Arrêté » = service injoignable. — = pas assez de trafic pour calculer.
        </p>
      </div>
      <div className="row">
        <a className="btn" href="http://localhost:3000" target="_blank" rel="noreferrer">Ouvrir Grafana</a>
        <a className="btn" href="http://localhost:9090/alerts" target="_blank" rel="noreferrer">Alertes Prometheus</a>
        <a className="btn" href="http://localhost:16686" target="_blank" rel="noreferrer">Traces (Jaeger)</a>
      </div>
    </>
  )
}
