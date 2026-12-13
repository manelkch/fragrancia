# ADR-010 — Studio campagnes marketing (RAG) : embeddings locaux, recherche hybride, rédaction Gemini

**Statut :** acceptée (13/12/2026) — bonus. Remplace le premier choix « tout Mistral » du même jour.

## Contexte

**Besoin :** l'application est un **outil interne** (consignes : « permettre à l'équipe de Market de… »), pas une
boutique pour les clients. L'équipe **marketing** (rôle `analyst`, « BI et marketing » dans les données) compose
chaque semaine des sélections (campagnes, fêtes) et rédige des contenus (newsletter, réseaux sociaux) dans un
catalogue de 2 000 parfums. Elle a besoin de retrouver des produits **en langage naturel**, **en stock**, et d'un
premier jet de texte **fondé sur les vraies fiches** (aucun produit, prix ni note inventé). Usages écartés (évolutions
possibles) : aide au service client, contrôle du catalogue.

**Contraintes :**
- **Fiabilité :** le texte ne doit s'appuyer que sur nos fiches (≈ 2 000 parfums actifs), et les citer.
- **Disponibilité :** une campagne ne doit jamais mettre en avant un produit en rupture.
- **Données mixtes :** descriptions en français, accords et notes en anglais (« Citrus », « Woody », « Bergamot »).
- **Filtres stricts :** un prix maximum ou une catégorie doivent être respectés exactement.
- **Coût :** zéro euro (projet étudiant). **Architecture :** un service ne lit jamais la base d'un autre ; secrets hors de Git.

## Ce que nous avons essayé (mesuré le 13/12)

| Option | Résultat |
|---|---|
| Tout Mistral (`mistral-embed` + `mistral-small`) | Pas d'offre API gratuite : HTTP 402 (code 2314) sans crédits prépayés |
| Tout Gemini gratuit (`gemini-embedding-001` + chat) | Embeddings de bonne qualité, mais quota gratuit de 100 embeddings par minute (1 fiche = 1) : 20 min d'indexation, quota journalier non publié |
| TF-IDF local (mots) | « agrumes » ne trouve pas « Citrus » (FR/EN mélangés) |
| **Embeddings locaux multilingues + glossaire olfactif + Gemini pour la réponse** | **Retenu** : gratuit, sans quota pour la recherche, 1 seul appel Gemini par question (≈ 1 s) |

## Décision

Nouveau service **`assistant`** (FastAPI, `/v1/assistant`, derrière la gateway, JWT ; questions : `analyst` et
`admin`, moindre privilège) et onglet **« Studio campagnes »** :
1. **Index** (`POST /v1/assistant/index`, admin seulement : opération technique) : fiches actives lues **via l'API GraphQL du
   Catalogue** avec le jeton de la personne qui indexe (aucun compte technique) ; vecteurs calculés **en local**
   (`paraphrase-multilingual-MiniLM-L12-v2`, fastembed/ONNX), gardés en mémoire et dans un volume.
2. **Question** (`POST /v1/assistant/ask`) : **filtres exacts d'abord** (prix, catégorie) ; **recherche hybride** =
   similarité cosinus sur la question enrichie par un glossaire FR → EN (agrumes → Citrus, boisé → Woody…)
   **+ bonus** pour chaque accord exact de la fiche ; **vérification du stock** des 12 meilleurs candidats (une seule
   requête GraphQL à alias au Catalogue, qui interroge Stock ; stock inconnu = produit écarté ; seuil réglable,
   10 unités par défaut à l'écran) ; texte rédigé par **Gemini** (`gemini-flash-lite-latest`, offre gratuite) au
   **format** choisi (sélection argumentée, newsletter de 180 à 250 mots, post réseaux sociaux) à partir des 5 meilleures fiches en stock,
   renvoyées comme sources avec leur stock. Le texte est un premier jet, à relire avant publication.
3. Les modèles sont isolés dans `clients/llm.py` (`embed`, `answer`) : les deux changements de fournisseur du
   13/12 n'ont touché que ce fichier et la configuration.

## Conséquences

- **Ce que ça apporte :** réponses fondées sur nos fiches, citées (#id, prix) ; prix maximum jamais dépassé ;
  la recherche ne fait sortir aucune donnée ; consignes du LLM séparées des données (fiches délimitées,
  déclarées comme données : protection contre l'injection de consignes).
- **Ce que ça coûte :** une clé Gemini gratuite (`GEMINI_API_KEY` dans `.env`) ; une limite d'appels dédiée à la
  gateway (20 questions par minute par IP) ; ≈ 3-4 min pour indexer sur un portable (modèle local sur CPU).
- **Risques :** offre gratuite de Gemini → les contenus envoyés (fiches publiques et questions, aucune donnée
  personnelle) peuvent servir à Google pour améliorer ses produits ; quota ou panne → 503 propre, le reste de la
  plateforme n'est pas touché ; index périmé après des changements du catalogue → bouton « Reconstruire l'index ».
- **Plan B :** offre payante (données non réutilisées) ou LLM local en production ; modèle d'embeddings plus grand
  (`multilingual-e5-large`) sur une machine plus puissante ; base vectorielle au-delà de quelques centaines de milliers
  de fiches ; réindexation automatique sur les événements du catalogue (Kafka).
