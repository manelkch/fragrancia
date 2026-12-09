// Tous les appels aux API passent par ce fichier (un seul endroit à modifier si une adresse change).
// Le jeton JWT est gardé en mémoire seulement : jamais dans localStorage (risque de vol en cas de faille XSS).

let token = null
let onUnauthorized = () => {}

export function setToken(value) {
  token = value
}

// App.jsx enregistre ici ce qu'il faut faire quand une API répond 401 (jeton expiré) : se déconnecter.
export function whenUnauthorized(callback) {
  onUnauthorized = callback
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

async function request(method, path, body, extraHeaders = {}) {
  const headers = { ...extraHeaders }
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  const response = await fetch(path, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await response.json().catch(() => null)

  if (response.status === 401 && token) onUnauthorized()
  if (!response.ok) {
    const message = data?.detail ?? `Erreur ${response.status}`
    throw new ApiError(response.status, typeof message === 'string' ? message : JSON.stringify(message))
  }
  return data
}

export const api = {
  get: (path) => request('GET', path),
  post: (path, body, headers) => request('POST', path, body, headers),
  put: (path, body) => request('PUT', path, body),
}

// ---------- Auth ----------

export async function login(email, password) {
  const { access_token } = await request('POST', '/v1/auth/login', { email, password })
  setToken(access_token)
  return api.get('/v1/auth/me') // { id, email, is_active, roles }
}

// ---------- GraphQL (Catalogue) ----------

// Une seule adresse pour tout le catalogue : on envoie la requête et ses variables.
// GraphQL répond 200 même en cas d'erreur métier : l'erreur est dans "errors", avec un code (FORBIDDEN, NOT_FOUND...).
export async function graphql(query, variables = {}) {
  const result = await api.post('/v1/graphql', { query, variables })
  if (result.errors?.length) {
    const first = result.errors[0]
    const error = new ApiError(200, first.message)
    error.code = first.extensions?.code
    throw error
  }
  return result.data
}
