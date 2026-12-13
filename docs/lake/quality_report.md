# Rapport qualité des données

Dernière exécution : `d3f43a388d82`. Généré automatiquement.

Règles : pas de valeur vide, pas de doublon, valeurs dans les bornes prévues. En staging, une ligne qui viole une règle est écartée dans `staging/_rejects/<jeu>` (avec la liste des règles violées). En curated, les incohérences entre domaines sont signalées sans supprimer la ligne.

| Jeu de données | Lignes contrôlées | Rejetées / signalées | Taux de réussite | Action | Détail par règle (lignes en erreur) |
|---|---|---|---|---|---|
| `curated.fact_order_items` | 3242 | 0 | 100.0 % | flagged (product_known = false) | aucune erreur |
| `staging.catalog` | 2000 | 0 | 100.0 % | rejected | aucune erreur |
| `staging.customers` | 3124 | 0 | 100.0 % | rejected | aucune erreur |
| `staging.order_items` | 3242 | 0 | 100.0 % | rejected | aucune erreur |
| `staging.orders` | 3162 | 0 | 100.0 % | rejected | aucune erreur |
| `staging.payments` | 3162 | 0 | 100.0 % | rejected | aucune erreur |
| `staging.stock` | 2000 | 0 | 100.0 % | rejected | aucune erreur |
| `staging.warehouses` | 4 | 0 | 100.0 % | rejected | aucune erreur |