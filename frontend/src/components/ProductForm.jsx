import { useEffect, useState } from 'react'
import { api, graphql } from '../api/client'
import { CATEGORIES, toCents } from '../format'

const CREATE = `mutation($input: ProductInput!) { createProduct(input: $input) { productId name } }`
const UPDATE = `mutation($id: Int!, $input: ProductUpdate!) { updateProduct(productId: $id, input: $input) { productId name } }`

// Fenêtre de création (product = null) ou de modification (product = la fiche à modifier).
export default function ProductForm({ product, onClose, onSaved }) {
  const editing = product !== null
  const [form, setForm] = useState({
    productId: '', brand: '', warehouseId: '', stock: '0',
    name: product?.name ?? '',
    category: product?.category ?? '',
    price: product ? (product.priceCents / 100).toFixed(2).replace('.', ',') : '',
  })
  const [errors, setErrors] = useState({})
  const [serverError, setServerError] = useState('')
  const [warehouses, setWarehouses] = useState(null) // null = liste non autorisée pour ce rôle

  // La liste des entrepôts vient de l'API Stock ; catalog_manager n'a pas le droit de la lire (403) :
  // dans ce cas on garde un simple champ numérique.
  useEffect(() => {
    if (!editing) api.get('/v1/warehouses').then(setWarehouses).catch(() => setWarehouses(null))
  }, [editing])

  const set = (field) => (event) => setForm({ ...form, [field]: event.target.value })

  function validate() {
    const e = {}
    if (form.name.trim().length < 3) e.name = '3 caractères minimum.'
    if (!CATEGORIES.includes(form.category)) e.category = 'Choisissez une catégorie.'
    if (toCents(form.price) === null || toCents(form.price) === 0) e.price = 'Entrez un prix supérieur à 0 (ex. 89,90).'
    if (!editing) {
      if (!/^\d+$/.test(form.productId) || Number(form.productId) < 1) e.productId = 'Entier positif (ex. 2001).'
      if (!/^\d+$/.test(form.warehouseId) || Number(form.warehouseId) < 1) e.warehouseId = 'Choisissez un entrepôt.'
      if (!/^\d+$/.test(form.stock)) e.stock = 'Nombre entier (0 ou plus).'
    }
    return e
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setServerError('')
    const e = validate()
    setErrors(e)
    if (Object.keys(e).length) return // le front refuse : l'API n'est même pas appelée

    try {
      if (editing) {
        await graphql(UPDATE, {
          id: product.productId,
          input: { name: form.name.trim(), category: form.category, priceCents: toCents(form.price) },
        })
      } else {
        await graphql(CREATE, {
          input: {
            productId: Number(form.productId),
            name: form.name.trim(),
            category: form.category,
            priceCents: toCents(form.price),
            attributes: form.brand.trim() ? { brand: form.brand.trim() } : {},
            warehouseId: Number(form.warehouseId),
            stockQuantity: Number(form.stock),
          },
        })
      }
      onSaved(editing ? 'Produit modifié (updateProduct)' : 'Produit créé avec sa ligne de stock (createProduct)')
    } catch (err) {
      // L'API revérifie tout : on affiche son refus (PRODUCT_EXISTS, entrepôt inconnu...).
      setServerError(err.message)
    }
  }

  const field = (name) => ({ 'aria-invalid': errors[name] ? 'true' : undefined })
  const error = (name) => errors[name] && <div className="e">{errors[name]}</div>

  return (
    <div className="back" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <form className="modal" role="dialog" aria-modal="true" onSubmit={handleSubmit} noValidate>
        <h2>{editing ? `Modifier « ${product.name} »` : 'Nouveau produit'}</h2>

        {!editing && (
          <div className="f2">
            <div className="f">
              <label htmlFor="f-id">N° produit *</label>
              <input id="f-id" inputMode="numeric" value={form.productId} onChange={set('productId')} {...field('productId')} />
              {error('productId')}
            </div>
            <div className="f">
              <label htmlFor="f-brand">Marque</label>
              <input id="f-brand" value={form.brand} onChange={set('brand')} />
            </div>
          </div>
        )}
        <div className="f">
          <label htmlFor="f-name">Nom *</label>
          <input id="f-name" maxLength={80} value={form.name} onChange={set('name')} {...field('name')} autoFocus />
          {error('name')}
        </div>
        <div className="f2">
          <div className="f">
            <label htmlFor="f-cat">Catégorie *</label>
            <select id="f-cat" value={form.category} onChange={set('category')} {...field('category')}>
              <option value="">Choisir…</option>
              {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
            </select>
            {error('category')}
          </div>
          <div className="f">
            <label htmlFor="f-price">Prix (€) *</label>
            <input id="f-price" inputMode="decimal" placeholder="89,90" value={form.price} onChange={set('price')} {...field('price')} />
            {error('price')}
          </div>
        </div>

        {editing ? (
          <div className="f">
            <label>Stock</label>
            <input value="Géré par le service Stock" disabled />
          </div>
        ) : (
          <div className="f2">
            <div className="f">
              <label htmlFor="f-wh">Entrepôt *</label>
              {warehouses ? (
                <select id="f-wh" value={form.warehouseId} onChange={set('warehouseId')} {...field('warehouseId')}>
                  <option value="">Choisir…</option>
                  {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                </select>
              ) : (
                <input id="f-wh" inputMode="numeric" placeholder="n° d'entrepôt" value={form.warehouseId}
                       onChange={set('warehouseId')} {...field('warehouseId')} />
              )}
              {error('warehouseId')}
            </div>
            <div className="f">
              <label htmlFor="f-stock">Stock initial *</label>
              <input id="f-stock" inputMode="numeric" value={form.stock} onChange={set('stock')} {...field('stock')} />
              {error('stock')}
            </div>
          </div>
        )}
        {!editing && <div className="f"><div className="h">Crée aussi la ligne de stock (saga : le produit est annulé si le stock échoue).</div></div>}

        {serverError && <div className="note" style={{ marginBottom: 12 }}>{serverError}</div>}
        <div className="row space" style={{ marginTop: 8 }}>
          <button type="button" className="btn" onClick={onClose}>Annuler</button>
          <button className="btn pri" type="submit">{editing ? 'Enregistrer' : 'Créer le produit'}</button>
        </div>
      </form>
    </div>
  )
}
