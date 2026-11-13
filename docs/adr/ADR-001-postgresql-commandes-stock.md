# ADR-001 — PostgreSQL pour les commandes et le stock

**Statut :** acceptée

## Contexte

**Besoin :** enregistrer les commandes, les paiements et le stock des parfums vendus sur Fragrancia.

**Contraintes :**
- **Quantité de données :** quelques milliers de commandes au départ, beaucoup plus pendant les soldes et à Noël.
- **Vitesse :** une commande doit être enregistrée en moins d'une seconde.
- **Exactitude :** les données doivent toujours être exactes, pour ne pas vendre un parfum qui n'est plus en stock.
- **Coût :** une solution gratuite et open source.

## Options

| Option | Points forts | Points faibles |
|---|---|---|
| **PostgreSQL** | Données toujours exactes ; une commande s'enregistre en entier ou pas du tout | Pour grandir, il faut d'abord un serveur plus puissant |
| MongoDB | Structure souple | Les opérations sur plusieurs documents sont plus lourdes |
| Cassandra | Supporte énormément de données | Les données peuvent être exactes avec un peu de retard seulement |

## Décision

Nous choisissons **PostgreSQL**.

**Pourquoi :** les données doivent toujours être exactes, pour ne pas vendre un produit qui n'est plus en stock. Entre des données toujours exactes et un service toujours disponible (CAP), nous choisissons **des données toujours exactes**.

## Conséquences

- **Ce que ça apporte :** les commandes, les paiements et le stock restent justes.
- **Ce que ça coûte :** pour grandir, on prend d'abord un serveur plus puissant, puis on ajoute des copies pour la lecture.
- **Risque :** un seul serveur pour tout le projet ; s'il tombe, les commandes s'arrêtent.
- **Plan B :** ajouter une copie du serveur qui prend le relais en cas de panne.