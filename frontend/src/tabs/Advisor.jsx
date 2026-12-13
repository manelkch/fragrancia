import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { CATEGORIES, euros, toCents } from '../format'

const FORMATS = [
  { id: 'selection', label: 'Sélection', hint: 'Liste argumentée, une ligne par parfum' },
  { id: 'newsletter', label: 'Newsletter', hint: 'Un titre et 3 ou 4 paragraphes (180 à 250 mots)' },
  { id: 'social', label: 'Post réseaux sociaux', hint: '50 mots au plus, avec hashtags' },
]
// Met en gras les noms des produits sources dans le texte généré (ils viennent des fiches, pas du modèle).
function withProductNames(text, names) {
  const escaped = names.filter(Boolean).map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  if (escaped.length === 0) return text
  const pattern = new RegExp(`(${escaped.sort((a, b) => b.length - a.length).join('|')})`, 'g')
  return text.split(pattern).map((part, i) => (names.includes(part) ? <b key={i}>{part}</b> : part))
}

const EXAMPLES = [
  { q: 'Fête des pères : des boisés épicés élégants', format: 'selection', max: '80' },
  { q: 'Newsletter d’été : parfums frais aux agrumes', format: 'newsletter', max: '60' },
  { q: 'Saint-Valentin : roses poudrées pour offrir', format: 'social', max: '' },
  { q: 'Noël : parfums ambrés et vanillés à offrir', format: 'newsletter', max: '100' },
]

// Onglet Studio campagnes (bonus, équipe marketing) : RAG sur les fiches du catalogue. Le service Assistant
// filtre (prix, catégorie), cherche par le sens, ne garde que les produits en stock (service Stock via le
// Catalogue), puis Gemini rédige le contenu demandé à partir de ces seules fiches, affichées comme sources.
export default function Advisor({ user }) {
  const [status, setStatus] = useState(null)
  const [question, setQuestion] = useState('')
  const [format, setFormat] = useState('selection')
  const [maxPrice, setMaxPrice] = useState('')
  const [category, setCategory] = useState('')
  const [minStock, setMinStock] = useState('10')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const isAdmin = user.roles.includes('admin')

  useEffect(() => { api.get('/v1/assistant/index').then(setStatus).catch((err) => setError(err.message)) }, [])

  async function buildIndex() {
    setBusy('index'); setError('')
    try { setStatus(await api.post('/v1/assistant/index')) } catch (err) { setError(err.message) } finally { setBusy('') }
  }

  function applyExample(ex) {
    setQuestion(ex.q); setFormat(ex.format); setMaxPrice(ex.max)
  }

  async function ask(event) {
    event.preventDefault()
    setError(''); setResult(null)
    const body = { question: question.trim(), format, top_k: 5, min_stock: Math.max(1, Number(minStock) || 1) }  // toujours en stock : une campagne ne met jamais en avant une rupture
    if (maxPrice.trim()) {
      const cents = toCents(maxPrice)
      if (!cents) { setError('Prix maximum : entrez un montant (ex. 60 ou 59,90).'); return }
      body.max_price_cents = cents
    }
    if (category) body.category = category
    setBusy('ask')
    try { setResult(await api.post('/v1/assistant/ask', body)) } catch (err) { setError(err.message) } finally { setBusy('') }
  }

  const formatLabel = (id) => FORMATS.find((f) => f.id === id)?.label ?? id

  return (
    <div className="grid two">
      <div className="grid" style={{ alignContent: 'start' }}>
        <form className="card" onSubmit={ask}>
          <h2>Votre campagne</h2>
          <div className="f">
            <label htmlFor="q">Que voulez-vous mettre en avant ?</label>
            <textarea id="q" rows={3} maxLength={500} value={question} onChange={(e) => setQuestion(e.target.value)}
                      placeholder="Ex. sélection d’automne : parfums ambrés et vanillés pour la newsletter" />
          </div>
          <div className="row" style={{ gap: 6, marginBottom: 12, flexWrap: 'wrap' }}>
            {EXAMPLES.map((ex) => <button key={ex.q} type="button" className="btn sm" onClick={() => applyExample(ex)}>{ex.q}</button>)}
          </div>

          <div className="f">
            <label>Format</label>
            <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
              {FORMATS.map((f) => (
                <button key={f.id} type="button" title={f.hint} onClick={() => setFormat(f.id)}
                        className={`btn sm ${format === f.id ? 'pri' : ''}`}>{f.label}</button>
              ))}
            </div>
            <div className="h">{FORMATS.find((f) => f.id === format).hint}</div>
          </div>

          <div className="f2">
            <div className="f">
              <label htmlFor="max">Prix maximum (€)</label>
              <input id="max" inputMode="decimal" placeholder="ex. 60" value={maxPrice} onChange={(e) => setMaxPrice(e.target.value)} />
            </div>
            <div className="f">
              <label htmlFor="cat">Catégorie</label>
              <select id="cat" value={category} onChange={(e) => setCategory(e.target.value)}>
                <option value="">Toutes</option>
                {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
              </select>
            </div>
          </div>
          <div className="f">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <label htmlFor="minstock" style={{ margin: 0 }}>Seulement les produits en stock, au moins</label>
              <input id="minstock" inputMode="numeric" value={minStock} onChange={(e) => setMinStock(e.target.value)}
                     style={{ width: 64, flex: 'none' }} />
              <span style={{ fontSize: 13, fontWeight: 500 }}>unités</span>
            </div>
            <div className="h">Une campagne ne doit jamais mettre en avant un produit en rupture.</div>
          </div>

          <button className="btn pri" type="submit" disabled={busy !== '' || question.trim().length < 3 || !status?.ready}>
            {busy === 'ask' ? 'Rédaction en cours…' : `Générer : ${formatLabel(format)}`}
          </button>
        </form>

        {error && <div className="note">{error}</div>}

        {result && (() => {
          const [title, ...rest] = result.answer.split('\n')
          const body = rest.join('\n').trim()
          const names = result.sources.map((s) => s.name)
          return (
          <div className="card generated">
            <div className="row space">
              <span className="pill p-info format-badge">{formatLabel(result.format)}</span>
              <button className="btn sm" type="button" onClick={() => navigator.clipboard?.writeText(result.answer)}>Copier le texte</button>
            </div>
            <h3 className="generated-title">{withProductNames(title.replace(/^#+\s*/, ''), names)}</h3>
            {body.split(/\n+/).map((para) => para.trim()).filter(Boolean).map((para, i) => (
              <p key={i} className="generated-body">{withProductNames(para, names)}</p>
            ))}
            <p className="sub">
              Rédigé par {result.model} à partir des {result.sources.length} fiche(s) ci-contre, et d’elles seules.
              À relire avant publication.
            </p>
          </div>
          )
        })()}
      </div>

      <div className="grid" style={{ alignContent: 'start' }}>
        <div className="card">
          <h2>Index du catalogue</h2>
          {!status && <p className="sub">Chargement…</p>}
          {status && (status.ready
            ? <p className="sub">{status.products} fiches actives indexées le {new Date(status.built_at).toLocaleString('fr-FR')}.</p>
            : <p className="sub">Pas encore construit : demandez à un administrateur de le construire.</p>)}
          {isAdmin && (
            <button className="btn" onClick={buildIndex} disabled={busy !== ''}>
              {busy === 'index' ? 'Indexation en cours (3 à 4 min)…' : status?.ready ? 'Reconstruire l’index' : 'Construire l’index'}
            </button>
          )}
        </div>

        {result && result.sources.length > 0 && (
          <div className="card catalog">
            <h2>Produits utilisés (sources)</h2>
            <div className="pgrid">
              {result.sources.map((s) => (
                <div key={s.product_id} className="prod">
                  <h3>{s.name}</h3>
                  <div className="c">{s.category} · <span className="mono">#{s.product_id}</span></div>
                  {s.brand && <div className="c">{s.brand}</div>}
                  <div className="pr">
                    <span className="mono"><b>{euros(s.price_cents)}</b></span>
                    <span className="c">{s.stock == null ? 'stock non vérifié' : `stock ${s.stock}`}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
