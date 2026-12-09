# Fragrancia — front (React + Vite)

Application des équipes Fragrancia : 6 onglets (Vue d'ensemble, Commandes, Catalogue, Logistique, Observabilité,
Accès & rôles), reprise de la maquette fournie (`docs/consignes/market-dashboard-reactif.html`) et branchée sur les
vraies API. Aucun chiffre écrit à la main : tout vient des services, via la gateway.

## Lancer

**Avec Docker** : `docker compose up` (à la racine) construit l'image (Node compile, nginx sert `dist/`) ;
l'application est sur http://localhost:8080, derrière la gateway.

**En développement** :

Prérequis : Node.js 18 ou plus, et la plateforme démarrée (`docker compose up -d` à la racine du dépôt).

```bash
cd frontend
npm install
npm run dev
```

Puis ouvrir http://localhost:5173 et se connecter avec un compte de démo (`admin@fragrancia.test`,
`catalog@…`, `analyst@…`, `logistics@…`, mot de passe = `DEMO_PASSWORD` du `.env`).

## Organisation

| Dossier / fichier | Rôle |
|---|---|
| `vite.config.js` | proxy `/v1` vers la gateway (localhost:8080) : un seul site pour le navigateur, pas de CORS |
| `src/api/client.js` | tous les appels aux API (jeton JWT en mémoire, 401 → déconnexion, `graphql()`) |
| `src/tabs/` | un composant par onglet, et `tabs.js` : onglets visibles selon le rôle |
| `src/components/` | page de connexion, formulaire produit |
| `src/format.js` | euros (montants en centimes), dates, statuts, catégories |

Masquer un onglet n'est qu'un confort : la sécurité, ce sont les 401 / 403 des API.
