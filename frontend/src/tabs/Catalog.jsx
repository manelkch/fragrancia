import { useEffect, useState } from 'react'
import { graphql } from '../api/client'
import ProductForm from '../components/ProductForm'
import { CATEGORIES, euros } from '../format'
import { canEditCatalog } from './tabs'

// On ne demande que les champs affichés : c'est l'intérêt de GraphQL.
const PRODUCTS = `
  query Products($search: String, $category: String, $status: ProductStatus) {
    products(search: $search, category: $category, status: $status, limit: 24) {
      productId name category priceCents status brand stock
    }
  }
`
const ARCHIVE = `mutation($id: Int!) { archiveProduct(productId: $id) { productId status } }`
const DELETE = `mutation($id: Int!) { deleteProduct(productId: $id) }`
const REACTIVATE = `mutation($id: Int!) { updateProduct(productId: $id, input: { status: active }) { productId status } }`

// Onglet Catalogue : fiches produits lues en GraphQL (service Catalogue, MongoDB).
export default function Catalog({ user }) {
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [showArchived, setShowArchived] = useState(false)
  const [products, setProducts] = useState(null)
  const [error, setError] = useState('')
  const canEdit = canEditCatalog(user.roles)
  const [toast, setToast] = useState(null) // { text, isError }
  const [editing, setEditing] = useState(undefined) // undefined = fermé, null = nouveau, objet = modifier

  function notify(text, isError = false) {
    setToast({ text, isError })
    setTimeout(() => setToast(null), 3500) // le message disparaît après 3,5 s
  }

  function archive(product) {
    graphql(ARCHIVE, { id: product.productId })
      .then(() => { notify(`« ${product.name} » archivé`); load() })
      .catch((err) => notify(err.message, true))
  }

  function reactivate(product) {
    graphql(REACTIVATE, { id: product.productId })
      .then(() => { notify(`« ${product.name} » réactivé`); load() })
      .catch((err) => notify(err.message, true))
  }

  function remove(product) {
    if (!window.confirm(`Supprimer « ${product.name} » ?`)) return
    graphql(DELETE, { id: product.productId })
      .then(() => { notify(`« ${product.name} » supprimé`); load() })
      .catch((err) => notify(
        err.code === 'PRODUCT_ORDERED' ? `Refusé : « ${product.name} » a déjà été commandé. Archivez-le plutôt.` : err.message,
        true,
      ))
  }

  function load() {
    setError('')
    graphql(PRODUCTS, {
      search: search.trim() || null,
      category: category || null,
      status: showArchived ? null : 'active', // sans la case : seulement les produits vendables
    })
      .then((data) => setProducts(data.products))
      .catch((err) => setError(err.message))
  }

  // Debounce : on attend 300 ms sans frappe avant d'appeler l'API (pas un appel par lettre tapée).
  useEffect(() => {
    const timer = setTimeout(load, 300)
    return () => clearTimeout(timer) // une nouvelle frappe annule l'appel prévu
  }, [search, category, showArchived]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="card catalog">
      <div className="row space tools" style={{ marginBottom: 14 }}>
        <div className="row" style={{ flex: 1, minWidth: 0 }}>
          <input type="search" placeholder="Rechercher un parfum" value={search}
                 onChange={(e) => setSearch(e.target.value)} aria-label="Rechercher un parfum" />
          <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Catégorie">
            <option value="">Toutes catégories</option>
            {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
          </select>
          {canEdit && (
            <label className="row" style={{ gap: 6, fontSize: 13 }}>
              <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
              Voir les archivés
            </label>
          )}
        </div>
        {canEdit && <button className="btn pri" onClick={() => setEditing(null)}>+ Nouveau produit</button>}
      </div>

      {!canEdit && (
        <div className="note" style={{ marginBottom: 14 }}>
          Lecture seule : seuls les rôles admin et catalog_manager peuvent créer, modifier ou supprimer un produit.
        </div>
      )}
      {error && <div className="note">{error}</div>}
      {!error && products === null && <p className="sub">Chargement…</p>}

      {products && products.length > 0 && (
        <div className="pgrid">
          {products.map((p) => (
            <div key={p.productId} className={`prod ${p.status === 'active' ? '' : 'off'}`}>
              <h3>{p.name}</h3>
              <div className="c">
                {p.category} · <span className="mono">#{p.productId}</span>{' '}
                {p.status !== 'active' && <span className="pill p-grey">archivé</span>}
              </div>
              {p.brand && <div className="c">{p.brand}</div>}
              <div className="pr">
                <span className="mono"><b>{euros(p.priceCents)}</b></span>
                <span className="c">{p.stock === null ? 'Stock indisponible' : `Stock ${p.stock}`}</span>
              </div>
                {canEdit && (
                <div className="row" style={{ marginTop: 6 }}>
                  <button className="btn sm" onClick={() => setEditing(p)}>Modifier</button>
                  {p.status === 'active'
                    ? <button className="btn sm" onClick={() => archive(p)}>Archiver</button>
                    : <button className="btn sm" onClick={() => reactivate(p)}>Réactiver</button>}
                  <button className="btn sm dng" onClick={() => remove(p)}>Supprimer</button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {products && products.length === 0 && <p className="sub">Aucun produit ne correspond.</p>}

      <p className="sub" style={{ marginTop: 14 }}>
        {products ? `${products.length} produit(s) affiché(s) (24 au maximum). ` : ''}
        Un produit déjà commandé ne se supprime pas : on l’archive.
      </p>
      {toast && <div className={`toast ${toast.isError ? 'err' : ''}`} role="status">{toast.text}</div>}
      {editing !== undefined && (
        <ProductForm
          product={editing}
          onClose={() => setEditing(undefined)}
          onSaved={(message) => { setEditing(undefined); notify(message); load() }}
        />
      )}
    </div>
  )
}
