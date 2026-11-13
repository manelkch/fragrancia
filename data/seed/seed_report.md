# Rapport de génération des données Fragrancia

Généré le 2026-11-12 21:19 UTC avec `seed.py` (graine 42).

| Table / collection | Lignes | Origine |
|---|---|---|
| MongoDB `market.catalog` | 2000 | Parfumo (réel) : nom, marque, année, accords, notes, parfumeurs, popularité. Prix : eBay (médiane €/ml par marque) pour 855 produits, règle pour les autres |
| `orders.customers` | 3124 | Clients réels Olist (customer_unique_id) ; noms et emails générés (@example.com) |
| `orders.orders` | 3162 | Olist, catégories perfumaria, dates décalées pour finir le 2026-11-12 |
| `orders.order_items` | 3242 | Produits du catalogue, prix du catalogue |
| `payments.payments` | 3162 | Déduits du statut des commandes ; refus au-delà de 500 € |
| `inventory.warehouses` | 4 | Générés (capacité calculée pour un taux de remplissage cible) |
| `inventory.stock` | 2000 | Généré : proportionnel aux ventes des 30 derniers jours et à la popularité ; ~2 % en rupture, ~4 % critiques |
| `auth.*` | 5 rôles, 5 comptes | Comptes de démonstration |

**Statuts des commandes :** CANCELLED 8, DELIVERED 3073, PAYMENT_FAILED 22, PREPARING 23, SHIPPED 36

**Remplissage des entrepôts :** Entrepôt Paris Nord 91%, Entrepôt Lyon Sud 61%, Entrepôt Lille 78%, Entrepôt Marseille 45%

**Annonces eBay exploitées :** 1792 · **Marques avec prix eBay :** 125
