# ADR-002 — MongoDB pour le catalogue

**Statut :** acceptée

## Contexte

**Besoin :** stocker les fiches des 2 000 parfums du catalogue Fragrancia.

**Contraintes :**
- **Quantité de données :** 2 000 parfums au départ, avec des fiches qui ne se ressemblent pas (certains parfums ont 3 notes, d'autres 15 ; certaines informations manquent).
- **Vitesse :** les fiches sont lues très souvent par les clients et doivent s'afficher rapidement.
- **Exactitude :** un petit retard sur une fiche n'est pas grave.
- **Coût :** une solution gratuite et open source.

## Options

| Option | Points forts | Points faibles |
|---|---|---|
| **MongoDB** | Chaque fiche peut avoir ses propres caractéristiques (schéma souple) | Pas de clé étrangère avec PostgreSQL |
| PostgreSQL | Une seule base pour tout le projet | Il faudrait une colonne pour chaque caractéristique possible, souvent vide |

## Décision

Nous choisissons **MongoDB**.

**Pourquoi :** les produits n'ont pas tous les mêmes caractéristiques (notes et accords pour un parfum, date de remplissage pour un décant), il faut donc un schéma souple. Entre des données toujours exactes et un service toujours disponible (CAP), nous choisissons **un service toujours disponible** : le catalogue doit toujours s'afficher, même si une fiche est mise à jour avec quelques secondes de retard (BASE).

## Conséquences

- **Ce que ça apporte :** on peut ajouter une nouvelle caractéristique sans changer la structure de la base.
- **Ce que ça coûte :** pas de clé étrangère. Le lien avec PostgreSQL passe par `product_id`, et c'est notre code qui doit le vérifier.
- **Risque :** une commande pourrait contenir un `product_id` qui n'existe pas dans le catalogue.
- **Plan B :** mettre le catalogue dans PostgreSQL, dans une colonne JSON.