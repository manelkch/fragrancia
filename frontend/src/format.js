// Mise en forme partagée par tous les onglets.

// Montants en centimes partout (règle du projet) -> affichage en euros.
export const euros = (cents) => (cents / 100).toLocaleString('fr-FR', { style: 'currency', currency: 'EUR' })

export const dateTime = (iso) =>
  new Date(iso).toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })

// Statuts de commande -> texte affiché et couleur du badge (classes p-ok, p-bad... de la maquette).
export const ORDER_STATUS = {
  PENDING: { label: 'En attente', tone: 'grey' },
  PAID: { label: 'Payée', tone: 'ok' },
  PREPARING: { label: 'En préparation', tone: 'info' },
  SHIPPED: { label: 'Expédiée', tone: 'info' },
  DELIVERED: { label: 'Livrée', tone: 'grey' },
  PAYMENT_FAILED: { label: 'Paiement en échec', tone: 'bad' },
  CANCELLED: { label: 'Annulée', tone: 'warn' },
}

// Catégories du catalogue (les mêmes que celles vérifiées par le service Catalogue).
export const CATEGORIES = [
  'Eau de Parfum', 'Eau de Toilette', 'Extrait de Parfum', 'Eau de Cologne', 'Brume parfumée', 'Huile & Solide',
]

// Prix tapé par l'utilisateur -> centimes (entier), ou null si ce n'est pas un prix valable.
// Math.round : 89.9 * 100 vaut 8990.000000000001 en JavaScript (calcul décimal approché).
//   "89,90" -> 8990    "89.9" -> 8990    "45" -> 4500    "abc" -> null    "-3" -> null    "" -> null
export function toCents(text) {
  if (text.trim() === '') return null
  const euros = Number(text.replace(',', '.'))
  if (!Number.isFinite(euros) || euros < 0) return null
  return Math.round(euros * 100)
}
