// Onglets et droits, repris de la maquette (ils correspondent à la matrice des droits des consignes).
// Ce n'est qu'un confort d'affichage : la vraie protection, ce sont les 401 / 403 des API.

export const TABS = [
  { id: 'overview', label: "Vue d'ensemble", title: "Vue d'ensemble", sub: 'Chiffres du jour et alertes' },
  { id: 'orders', label: 'Commandes', title: 'Commandes', sub: 'Flux transactionnel — PostgreSQL (schéma orders)' },
  { id: 'catalog', label: 'Catalogue', title: 'Catalogue produits', sub: 'MongoDB · CRUD via GraphQL' },
  { id: 'logistics', label: 'Logistique', title: 'Logistique & stocks', sub: 'Entrepôts et taux de remplissage' },
  { id: 'observability', label: 'Observabilité', title: 'Observabilité plateforme', sub: 'Microservices, API & streaming' },
  { id: 'advisor', label: 'Studio campagnes', title: 'Studio campagnes', sub: 'Bonus — sélections et contenus marketing à partir du catalogue (RAG, Gemini)' },
  { id: 'access', label: 'Accès & rôles', title: 'Accès & rôles', sub: 'Service Auth (schéma PostgreSQL auth)' },
]

const TABS_BY_ROLE = {
  admin: ['overview', 'orders', 'catalog', 'logistics', 'observability', 'access', 'advisor'],
  catalog_manager: ['overview', 'catalog'],
  analyst: ['overview', 'orders', 'catalog', 'logistics', 'observability', 'advisor'],
  logistics: ['overview', 'orders', 'catalog', 'logistics'],
}

// Un utilisateur peut avoir plusieurs rôles : il voit la réunion de leurs onglets.
export function allowedTabs(roles) {
  const allowed = new Set(roles.flatMap((role) => TABS_BY_ROLE[role] ?? []))
  return TABS.filter((tab) => allowed.has(tab.id)).map((tab) => tab.id)
}

export function canEditCatalog(roles) {
  return roles.includes('admin') || roles.includes('catalog_manager')
}

// Un client du site (rôle customer, sans rôle interne) va dans la boutique, pas dans l'espace équipe.
export function isCustomer(roles) {
  return roles.includes('customer') && !roles.some((r) => r in TABS_BY_ROLE || r === 'service_account')
}
