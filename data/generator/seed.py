#!/usr/bin/env python3
"""
Fragrancia — génération des données de départ (seed) pour PostgreSQL et MongoDB.

Sources utilisées (dans data/raw/) :
  - parfumo_data_clean.csv         catalogue réel (Parfumo)                      OBLIGATOIRE
  - ebay/*.csv                     annonces eBay de parfums (prix réels)          optionnel
  - olist/*.csv                    Brazilian E-Commerce Public Dataset by Olist   optionnel
                                   (commandes réelles, catégorie « perfumaria »)

Ce qui manque est complété automatiquement (noms et emails des clients, prix si eBay absent,
commandes si Olist absent, entrepôts, stock, comptes de démonstration).

Sorties (dans --out, par défaut data/seed/) :
  - postgres_seed.sql   INSERT pour orders, payments, inventory (vide les tables avant)
  - auth_seed.sql       rôles + comptes de démo, mot de passe haché en bcrypt par PostgreSQL
  - catalog.json        produits au format Extended JSON (types int/date respectés) pour mongoimport
  - seed_report.md      ce qui a été généré, d'où vient chaque donnée

Exemple :
  python3 data/generator/seed.py --parfumo data/raw/parfumo_data_clean.csv \
          --ebay-dir data/raw/ebay --olist-dir data/raw/olist --out data/seed

Dépendances : pandas, numpy. Faker est utilisé s'il est installé (sinon listes de noms intégrées).
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import json
import math
import os
import re
import unicodedata

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------------------
# Paramètres métier
# --------------------------------------------------------------------------------------
# Catégorie de vente déduite de la concentration Parfumo -> (contenances possibles en ml, prix €/ml de référence)
CATEGORIES = {
    "Extrait de Parfum": ([50, 100], 2.40),
    "Eau de Parfum":     ([50, 100], 1.30),
    "Eau de Toilette":   ([50, 100], 0.95),
    "Eau de Cologne":    ([100, 200], 0.60),
    "Brume parfumée":    ([100, 250], 0.16),
    "Huile & Solide":    ([10, 30], 3.20),
}
# Multiplicateur appliqué au prix €/ml moyen d'une marque sur eBay (toutes concentrations confondues)
EBAY_CATEGORY_FACTOR = {"Extrait de Parfum": 1.6, "Eau de Parfum": 1.1, "Eau de Toilette": 0.85,
                        "Eau de Cologne": 0.6, "Brume parfumée": 0.15, "Huile & Solide": 1.8}
PRICE_MIN_CENTS, PRICE_MAX_CENTS = 990, 45000
PAYMENT_LIMIT_CENTS = 50000          # règle simulée du service Paiement : refus au-delà de 500 €

WAREHOUSES = [  # nom, taux de remplissage visé (pour que l'onglet Logistique soit parlant)
    ("Entrepôt Paris Nord", 0.91),
    ("Entrepôt Lyon Sud", 0.61),
    ("Entrepôt Lille", 0.78),
    ("Entrepôt Marseille", 0.45),
]

ROLES = [
    ("admin", "Responsable de la plateforme : tout lire, tout écrire, gérer les utilisateurs"),
    ("catalog_manager", "Équipe catalogue : créer et modifier les produits et les prix"),
    ("analyst", "Équipe BI et marketing : lecture seule"),
    ("logistics", "Équipe logistique : lire les commandes, mettre à jour stocks et entrepôts"),
    ("service_account", "Compte technique utilisé entre services"),
    ("customer", "Client du site : lire le catalogue, commander, lire ses propres commandes"),
]
DEMO_USERS = [
    ("admin@fragrancia.test", "admin"),
    ("catalog@fragrancia.test", "catalog_manager"),
    ("analyst@fragrancia.test", "analyst"),
    ("logistics@fragrancia.test", "logistics"),
    ("svc-orders@fragrancia.test", "service_account"),
    ("svc-catalog@fragrancia.test", "service_account"),
    # Comptes clients de démo : même email que des clients existants (orders.customers 1 et 2), c'est ce qui
    # rattache le compte au client (le jeton ne contient pas d'email).
    ("lucie.marie@example.com", "customer"),
    ("andre.traore@example.com", "customer"),
]

OLIST_STATUS = {  # statut Olist -> statut Fragrancia
    "delivered": "DELIVERED", "shipped": "SHIPPED", "invoiced": "PREPARING", "processing": "PREPARING",
    "approved": "PAID", "created": "PENDING", "unavailable": "CANCELLED", "canceled": "CANCELLED",
}

FIRST_NAMES = ("Camille Léa Manon Chloé Inès Sarah Jade Louise Emma Alice Lina Zoé Yasmine Clara Anaïs Nora "
               "Lucas Hugo Louis Gabriel Adam Nathan Théo Yanis Mehdi Raphaël Arthur Jules Karim Sami Enzo Paul "
               "Maxime Thomas Antoine Julien Sofia Mila Rose Amira Salomé Elise").split()
LAST_NAMES = ("Martin Bernard Dubois Thomas Robert Richard Petit Durand Leroy Moreau Simon Laurent Lefebvre "
              "Michel Garcia David Bertrand Roux Vincent Fournier Morel Girard André Mercier Dupont Lambert "
              "Bonnet François Martinez Legrand Garnier Faure Rousseau Blanc Guerin Muller Henry Roussel "
              "Benali Haddad Nguyen Diallo Rossi Lopez Fontaine Chevalier").split()


# --------------------------------------------------------------------------------------
# Utilitaires
# --------------------------------------------------------------------------------------
def norm(s: str) -> str:
    """Normalise un nom de marque pour faire la correspondance Parfumo <-> eBay."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def stable_rand(key: str) -> float:
    """Nombre pseudo-aléatoire stable dans [0, 1) dérivé d'une chaîne (même marque -> même valeur)."""
    return int(hashlib.md5(key.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def split_list(v) -> list[str]:
    if pd.isna(v) or str(v).strip() in ("", "NA"):
        return []
    return [x.strip() for x in str(v).split(",") if x.strip()]


def sql_str(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "NULL"
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (dt.datetime, pd.Timestamp)):
        return "'" + pd.Timestamp(v).strftime("%Y-%m-%d %H:%M:%S%z").replace("+0000", "+00") + "'"
    return "'" + str(v).replace("'", "''") + "'"


def insert_sql(table: str, cols: list[str], rows: list[tuple], batch: int = 1000) -> str:
    out = []
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        values = ",\n".join("(" + ", ".join(sql_str(v) for v in r) + ")" for r in chunk)
        out.append(f"INSERT INTO {table} ({', '.join(cols)}) VALUES\n{values};")
    return "\n".join(out)


def round_price(cents: float) -> int:
    """Arrondit à un prix « commercial » se terminant par ,90 (ex. 89,90 €)."""
    euros = max(PRICE_MIN_CENTS, min(PRICE_MAX_CENTS, cents)) / 100
    return int(max(9, math.floor(euros)) * 100 + 90)


# --------------------------------------------------------------------------------------
# 1. Catalogue (Parfumo)
# --------------------------------------------------------------------------------------
def category_of(concentration, name: str):
    """Ramène les ~400 libellés de concentration Parfumo à 6 catégories de vente. None = exclu (après-rasage…)."""
    c = str(concentration).lower() if not pd.isna(concentration) else ""
    n = name.lower()
    text = c or n  # si la concentration manque, on cherche dans le nom (« … Eau de Parfum »)
    if any(k in text for k in ("shave", "rasage", "dopobarba", "dopo barba", "shower", "lotion", "deodorant")):
        return None
    if "eau de parfum" in text or "edp" in text:
        return "Eau de Parfum"
    if "eau de toilette" in text or "toilet water" in text or "edt" in text:
        return "Eau de Toilette"
    if any(k in text for k in ("extrait", "extracto", "estratto", "elixir", "pure perfume", "pure parfum",
                               "parfum de toilette")) or c in ("parfum", "perfume", "profumo", "concentrated perfume"):
        return "Extrait de Parfum"
    if "cologne" in text or "colonia" in text or "eau fraîche" in text:
        return "Eau de Cologne"
    if any(k in text for k in ("mist", "brume", "body spray", "splash", "hair", "cheveux", "all-over")):
        return "Brume parfumée"
    if any(k in text for k in ("oil", "huile", "olio", "solid", "solide", "attar", "balm", "cream", "concr")):
        return "Huile & Solide"
    if c:            # libellé connu mais inclassable : on écarte
        return None
    return "IMPUTED"  # aucune info : on déduira plus bas


def clean_name(name: str, brand: str) -> str:
    """« Million Paco Rabanne 2008 Eau de Toilette » -> « Million »."""
    m = re.search(r"\s+" + re.escape(brand) + r"\s+(\d{4}|eau|extrait|parfum|cologne)\b", name, flags=re.I)
    cleaned = name[:m.start()] if m else name
    return cleaned.strip() or name.strip()


def load_catalog(path: str, size: int, rng: np.random.Generator) -> pd.DataFrame:
    d = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=["NA", ""])
    d = d[(d["URL"] != "URL") & d["Name"].notna() & d["Brand"].notna()]      # lignes d'en-tête répétées
    d = d.drop_duplicates("URL").copy()
    d["Rating_Count"] = pd.to_numeric(d["Rating_Count"], errors="coerce").fillna(0)
    d["Rating_Value"] = pd.to_numeric(d["Rating_Value"], errors="coerce")
    d["Release_Year"] = pd.to_numeric(d["Release_Year"], errors="coerce")
    d = d[(d["Release_Year"].isna()) | (d["Release_Year"].between(1900, 2026))]

    d["category"] = [category_of(c, n) for c, n in zip(d["Concentration"], d["Name"])]
    d = d[d["category"].notna()]
    # On garde des fiches exploitables : au moins des accords ou des notes
    has_info = d["Main_Accords"].notna() | d["Top_Notes"].notna() | d["Middle_Notes"].notna()
    d = d[has_info]
    imputed = d["category"] == "IMPUTED"
    d.loc[imputed, "category"] = np.where(d.loc[imputed, "Release_Year"].fillna(2010) >= 1995,
                                          "Eau de Parfum", "Eau de Toilette")
    d["category_imputed"] = imputed

    # Les plus populaires d'abord (nombre d'avis), puis tirage pour compléter
    d = d.sort_values(["Rating_Count", "Rating_Value"], ascending=False)
    top = d.head(size).copy().reset_index(drop=True)
    top["product_id"] = np.arange(1, len(top) + 1)
    top["clean_name"] = [clean_name(n, b) for n, b in zip(top["Name"], top["Brand"])]
    top["size_ml"] = [CATEGORIES[c][0][int(rng.integers(0, 2))] for c in top["category"]]
    return top


# --------------------------------------------------------------------------------------
# 2. Prix (eBay si disponible, sinon règle)
# --------------------------------------------------------------------------------------
def load_ebay_prices(ebay_dir: str | None, usd_eur: float) -> tuple[dict, int]:
    """Retourne {marque normalisée: prix médian en €/ml} calculé sur les annonces eBay."""
    if not ebay_dir or not glob.glob(os.path.join(ebay_dir, "*.csv")):
        return {}, 0
    frames = [pd.read_csv(f) for f in glob.glob(os.path.join(ebay_dir, "*.csv"))]
    e = pd.concat(frames, ignore_index=True)
    e.columns = [c.strip().lower() for c in e.columns]
    if not {"brand", "title", "price"} <= set(e.columns):
        print(f"! eBay : colonnes inattendues {list(e.columns)}, prix eBay ignorés")
        return {}, 0
    vol = e["title"].astype(str).str.extract(r"(\d+(?:[.,]\d+)?)\s*(ml|fl\.?\s*oz|oz)\b", flags=re.I)
    qty = pd.to_numeric(vol[0].str.replace(",", "."), errors="coerce")
    ml = np.where(vol[1].str.lower().str.startswith("ml"), qty, qty * 29.57)
    e["ml"] = ml
    e["price"] = pd.to_numeric(e["price"], errors="coerce")
    e = e[(e["ml"].between(5, 250)) & (e["price"] > 1) & e["brand"].notna()]
    e["eur_per_ml"] = e["price"] * usd_eur / e["ml"]
    e["bkey"] = e["brand"].map(norm)
    g = e.groupby("bkey")["eur_per_ml"].agg(["median", "count"])
    g = g[g["count"] >= 3]
    return g["median"].to_dict(), len(e)


def price_products(cat: pd.DataFrame, ebay: dict, rng: np.random.Generator) -> pd.DataFrame:
    prices, sources = [], []
    for brand, category, ml, rating in zip(cat["Brand"], cat["category"], cat["size_ml"], cat["Rating_Value"]):
        key = norm(brand)
        if key in ebay:
            eur_ml = ebay[key] * EBAY_CATEGORY_FACTOR[category]
            src = "ebay_brand_median"
        else:
            # facteur de marque stable (entre 0,55 et 2,6) : une même marque garde le même niveau de prix
            brand_factor = 0.55 + 2.05 * stable_rand(key) ** 1.6
            quality = 1 + (0 if pd.isna(rating) else (rating - 7.3) * 0.08)
            eur_ml = CATEGORIES[category][1] * brand_factor * quality
            src = "rule"
        noise = rng.normal(1, 0.05)
        prices.append(round_price(eur_ml * ml * noise * 100))
        sources.append(src)
    cat["price_cents"] = prices
    cat["price_source"] = sources
    return cat


def catalog_documents(cat: pd.DataFrame, indexed_at: str, rng: np.random.Generator) -> list[dict]:
    docs = []
    for r in cat.itertuples(index=False):
        accords = split_list(r.Main_Accords)
        notes = {"top": split_list(r.Top_Notes), "heart": split_list(r.Middle_Notes), "base": split_list(r.Base_Notes)}
        perfumers = [p.split(" / ")[0].strip() for p in split_list(r.Perfumers)]
        year = None if pd.isna(r.Release_Year) else int(r.Release_Year)
        attributes = {
            "brand": r.Brand,
            "concentration": r.category,
            "concentration_source": "imputed" if r.category_imputed else "parfumo",
            "size_ml": {"$numberInt": str(int(r.size_ml))},
            "accords": accords,
            "notes": notes,
            "perfumers": perfumers,
            "rating_value": None if pd.isna(r.Rating_Value) else float(r.Rating_Value),
            "rating_count": {"$numberInt": str(int(r.Rating_Count))},
            "price_source": r.price_source,
            "source_url": r.URL,
        }
        if year:
            attributes["release_year"] = {"$numberInt": str(year)}
        desc = f"{r.category} de {r.Brand}" + (f" ({year})" if year else "") + "."
        if accords:
            desc += " Accords : " + ", ".join(accords[:4]).lower() + "."
        if notes["top"]:
            desc += " Notes de tête : " + ", ".join(notes["top"][:3]).lower() + "."
        docs.append({
            "product_id": {"$numberInt": str(int(r.product_id))},
            "name": r.clean_name,
            "category": r.category,
            "price_cents": {"$numberInt": str(int(r.price_cents))},
            "status": "inactive" if rng.random() < 0.03 else "active",
            "tags": sorted({a.lower() for a in accords} | {r.Brand.lower()}),
            "description": desc,
            "attributes": {k: v for k, v in attributes.items() if v not in (None, [], "")},
            "indexed_at": {"$date": indexed_at},
        })
    return docs


# --------------------------------------------------------------------------------------
# 3. Clients
# --------------------------------------------------------------------------------------
class People:
    def __init__(self, seed: int):
        try:
            from faker import Faker
            self.fake = Faker("fr_FR")
            self.fake.seed_instance(seed)
        except ImportError:
            self.fake = None
        self.rng = np.random.default_rng(seed)
        self.used = set()

    def person(self) -> tuple[str, str]:
        if self.fake:
            first, last = self.fake.first_name(), self.fake.last_name()
        else:
            first, last = self.rng.choice(FIRST_NAMES), self.rng.choice(LAST_NAMES)
        base = norm(first) + "." + norm(last)
        email, i = f"{base}@example.com", 1
        while email in self.used:  # emails uniques (contrainte UNIQUE)
            i += 1
            email = f"{base}{i}@example.com"
        self.used.add(email)
        return f"{first} {last}", email


# --------------------------------------------------------------------------------------
# 4. Commandes : Olist (réel) ou génération
# --------------------------------------------------------------------------------------
def orders_from_olist(olist_dir: str, cat: pd.DataFrame, categories: list[str], end: pd.Timestamp):
    f = lambda name: os.path.join(olist_dir, name)
    orders = pd.read_csv(f("olist_orders_dataset.csv"), parse_dates=["order_purchase_timestamp", "order_approved_at"])
    items = pd.read_csv(f("olist_order_items_dataset.csv"))
    products = pd.read_csv(f("olist_products_dataset.csv"))
    customers = pd.read_csv(f("olist_customers_dataset.csv"))

    keep = products[products["product_category_name"].isin(categories)]["product_id"]
    items = items[items["product_id"].isin(keep)]
    # Correspondance produit Olist -> parfum Fragrancia : le N-ième produit le plus vendu chez Olist
    # devient le N-ième parfum le plus populaire du catalogue (rang contre rang).
    olist_rank = items["product_id"].value_counts().index.tolist()
    pid_sorted = cat.sort_values("Rating_Count", ascending=False)["product_id"].tolist()
    mapping = {op: pid_sorted[i % len(pid_sorted)] for i, op in enumerate(olist_rank)}
    items = items.assign(product_id=items["product_id"].map(mapping))
    lines = items.groupby(["order_id", "product_id"]).size().reset_index(name="quantity")

    orders = orders[orders["order_id"].isin(lines["order_id"])].merge(customers, on="customer_id")
    for col in ("order_purchase_timestamp", "order_approved_at"):   # Olist est en heure de São Paulo
        orders[col] = pd.to_datetime(orders[col]).dt.tz_localize("America/Sao_Paulo").dt.tz_convert("UTC")
    shift = end - orders["order_purchase_timestamp"].max()          # on ramène les dates à aujourd'hui
    orders["created_at"] = orders["order_purchase_timestamp"] + shift
    orders["approved_at"] = orders["order_approved_at"] + shift
    orders["status"] = orders["order_status"].map(OLIST_STATUS).fillna("PENDING")
    orders["customer_key"] = orders["customer_unique_id"]
    return orders[["order_id", "customer_key", "status", "created_at", "approved_at"]], lines, "olist"


def orders_generated(cat: pd.DataFrame, n_orders: int, n_customers: int, days: int,
                     end: pd.Timestamp, rng: np.random.Generator):
    weights = (cat["Rating_Count"].to_numpy() + 5) ** 0.8
    weights = weights / weights.sum()
    hour_w = np.array([1, .5, .3, .2, .2, .3, .8, 1.5, 2.5, 3.5, 4.5, 5.5, 7, 7.5, 6, 5.5, 5.5, 6.5, 8, 8.5, 8, 6, 4, 2])
    hour_w = hour_w / hour_w.sum()
    # Jours : plus de commandes en fin d'année (Black Friday, Noël) et le week-end
    day_offsets = np.arange(days)
    dates = end.normalize() - pd.to_timedelta(day_offsets, unit="D")
    day_w = np.array([(1.8 if d.month in (11, 12) else 1.0) * (1.25 if d.dayofweek >= 5 else 1.0) for d in dates])
    day_w = day_w / day_w.sum()

    rows, lines = [], []
    for oid in range(1, n_orders + 1):
        day = dates[rng.choice(days, p=day_w)]
        ts = day + pd.Timedelta(hours=int(rng.choice(24, p=hour_w)), minutes=int(rng.integers(0, 60)),
                                seconds=int(rng.integers(0, 60)))
        if ts > end:
            ts = end - pd.Timedelta(minutes=int(rng.integers(1, 600)))
        age = (end - ts).days
        r = rng.random()
        if r < 0.015:
            status = "PAYMENT_FAILED"
        elif r < 0.035:
            status = "CANCELLED"
        elif age >= 6:
            status = "DELIVERED"
        elif age >= 2:
            status = "SHIPPED"
        else:
            status = "PREPARING" if rng.random() < 0.6 else "PAID"
        cust = int(rng.integers(1, n_customers + 1))
        rows.append((oid, cust, status, ts, ts + pd.Timedelta(minutes=int(rng.integers(1, 15)))))
        n_lines = rng.choice([1, 2, 3], p=[0.72, 0.21, 0.07])
        for pid in rng.choice(cat["product_id"].to_numpy(), size=n_lines, replace=False, p=weights):
            lines.append((oid, int(pid), int(rng.choice([1, 2], p=[0.9, 0.1]))))
    orders = pd.DataFrame(rows, columns=["order_id", "customer_key", "status", "created_at", "approved_at"])
    lines = pd.DataFrame(lines, columns=["order_id", "product_id", "quantity"])
    return orders, lines, "generated"


# --------------------------------------------------------------------------------------
# 5. Programme principal
# --------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parfumo", default="data/raw/parfumo_data_clean.csv")
    ap.add_argument("--ebay-dir", default="data/raw/ebay")
    ap.add_argument("--olist-dir", default="data/raw/olist")
    ap.add_argument("--olist-categories", default="perfumaria",
                    help="catégories Olist à garder, séparées par des virgules (ex. perfumaria,beleza_saude)")
    ap.add_argument("--out", default="data/seed")
    ap.add_argument("--catalog-size", type=int, default=2000)
    ap.add_argument("--orders", type=int, default=6000, help="nombre de commandes si Olist est absent")
    ap.add_argument("--customers", type=int, default=3000, help="nombre de clients si Olist est absent")
    ap.add_argument("--days", type=int, default=180, help="historique généré (jours) si Olist est absent")
    ap.add_argument("--usd-eur", type=float, default=0.92, help="taux de conversion des prix eBay (USD -> EUR)")
    ap.add_argument("--end", default=None, help="date de la dernière commande (défaut : maintenant, UTC)")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    rng = np.random.default_rng(a.seed)
    end = pd.Timestamp(a.end, tz="UTC") if a.end else pd.Timestamp.now(tz="UTC").floor("s")
    os.makedirs(a.out, exist_ok=True)

    # --- Catalogue + prix
    cat = load_catalog(a.parfumo, a.catalog_size, rng)
    ebay, ebay_rows = load_ebay_prices(a.ebay_dir, a.usd_eur)
    cat = price_products(cat, ebay, rng)
    docs = catalog_documents(cat, end.strftime("%Y-%m-%dT%H:%M:%SZ"), rng)
    with open(os.path.join(a.out, "catalog.json"), "w", encoding="utf-8") as fh:
        json.dump(docs, fh, ensure_ascii=False, indent=1)
    price_of = dict(zip(cat["product_id"], cat["price_cents"]))

    # --- Commandes
    olist_ok = a.olist_dir and os.path.exists(os.path.join(a.olist_dir, "olist_orders_dataset.csv"))
    if olist_ok:
        orders, lines, orders_src = orders_from_olist(a.olist_dir, cat, a.olist_categories.split(","), end)
    else:
        orders, lines, orders_src = orders_generated(cat, a.orders, a.customers, a.days, end, rng)

    # Identifiants séquentiels (SERIAL) + prix du catalogue
    orders = orders.sort_values("created_at").reset_index(drop=True)
    oid_map = {k: i + 1 for i, k in enumerate(orders["order_id"])}
    orders["id"] = orders["order_id"].map(oid_map)
    lines["order_id"] = lines["order_id"].map(oid_map)
    lines = lines.dropna(subset=["order_id"]).astype({"order_id": int})
    lines["unit_price_cents"] = lines["product_id"].map(price_of)
    lines = lines.sort_values(["order_id", "product_id"]).reset_index(drop=True)
    lines["id"] = np.arange(1, len(lines) + 1)
    totals = (lines["quantity"] * lines["unit_price_cents"]).groupby(lines["order_id"]).sum()
    orders["total_cents"] = orders["id"].map(totals).fillna(0).astype(int)

    # Règle du service Paiement : au-delà de 500 €, paiement refusé
    over = orders["total_cents"] > PAYMENT_LIMIT_CENTS
    orders.loc[over & orders["status"].ne("CANCELLED"), "status"] = "PAYMENT_FAILED"
    # Olist n'a pas d'échec de paiement : une partie des annulations devient un refus de paiement
    if orders_src == "olist":
        canc = orders.index[orders["status"].eq("CANCELLED")]
        orders.loc[rng.choice(canc, size=len(canc) // 2, replace=False), "status"] = "PAYMENT_FAILED"

    # --- Clients
    people = People(a.seed)
    cust_keys = orders["customer_key"].drop_duplicates().tolist()
    cust_map = {k: i + 1 for i, k in enumerate(cust_keys)}
    customers = [(cust_map[k], *people.person()) for k in cust_keys]
    orders["customer_id"] = orders["customer_key"].map(cust_map)

    # --- Paiements (un par commande, sauf commande en attente)
    pay_status = {"PAID": "AUTHORIZED", "PREPARING": "AUTHORIZED", "SHIPPED": "AUTHORIZED",
                  "DELIVERED": "AUTHORIZED", "PAYMENT_FAILED": "REFUSED", "CANCELLED": "REFUNDED"}
    pays = orders[orders["status"].isin(pay_status.keys())].copy()
    pays["pstatus"] = pays["status"].map(pay_status)
    pays["paid_at"] = pays["approved_at"].fillna(pays["created_at"] + pd.Timedelta(minutes=3))
    pays.loc[pays["paid_at"] < pays["created_at"], "paid_at"] = pays["created_at"] + pd.Timedelta(minutes=3)

    # --- Stock : un entrepôt par produit (product_id est la clé primaire de inventory.stock)
    sold_30d = lines.merge(orders[["id", "created_at"]], left_on="order_id", right_on="id")
    sold_30d = sold_30d[sold_30d["created_at"] >= end - pd.Timedelta(days=30)]
    sold_30d = sold_30d.groupby("product_id")["quantity"].sum()
    stock = []
    for pid, rc in zip(cat["product_id"], cat["Rating_Count"]):
        wh = int(rng.choice(len(WAREHOUSES), p=[0.35, 0.25, 0.22, 0.18])) + 1
        qty = int(8 + 1.5 * sold_30d.get(pid, 0) + math.sqrt(rc) * 2 + rng.integers(0, 25))
        r = rng.random()
        if r < 0.02:
            qty = 0                               # rupture
        elif r < 0.06:
            qty = int(rng.integers(1, 6))         # stock critique -> alertes
        stock.append((pid, wh, qty))
    stock_df = pd.DataFrame(stock, columns=["product_id", "warehouse_id", "quantity"])
    per_wh = stock_df.groupby("warehouse_id")["quantity"].sum()
    warehouses = [(i + 1, name, int(math.ceil(per_wh.get(i + 1, 1) / target)))
                  for i, (name, target) in enumerate(WAREHOUSES)]

    # --- Écriture SQL
    o_rows = [(r.id, r.customer_id, r.status, int(r.total_cents), r.created_at) for r in orders.itertuples()]
    l_rows = [(r.id, r.order_id, int(r.product_id), int(r.quantity), int(r.unit_price_cents)) for r in lines.itertuples()]
    p_rows = [(i + 1, r.id, int(r.total_cents), r.pstatus, r.paid_at)
              for i, r in enumerate(pays.sort_values("paid_at").itertuples())]
    p_rows = [r for r in p_rows if r[2] > 0]

    sql = [
        "-- Fragrancia — données de départ générées par data/generator/seed.py",
        f"-- Généré le {end:%Y-%m-%d %H:%M} UTC · commandes : {orders_src} · prix : "
        f"{'eBay + règle' if ebay else 'règle'}",
        "BEGIN;",
        "TRUNCATE orders.order_items, orders.orders, orders.customers, payments.payments,"
        " inventory.stock, inventory.warehouses RESTART IDENTITY CASCADE;",
        insert_sql("orders.customers", ["id", "name", "email"], customers),
        insert_sql("orders.orders", ["id", "customer_id", "status", "total_cents", "created_at"], o_rows),
        insert_sql("orders.order_items", ["id", "order_id", "product_id", "quantity", "unit_price_cents"], l_rows),
        insert_sql("payments.payments", ["id", "order_id", "amount_cents", "status", "created_at"], p_rows),
        insert_sql("inventory.warehouses", ["id", "name", "capacity_units"], warehouses),
        insert_sql("inventory.stock", ["product_id", "warehouse_id", "quantity"],
                   [tuple(int(x) for x in r) for r in stock]),
    ]
    for t in ["orders.customers", "orders.orders", "orders.order_items", "payments.payments", "inventory.warehouses"]:
        sql.append(f"DO $$ BEGIN PERFORM setval(pg_get_serial_sequence('{t}', 'id'), "
                   f"(SELECT COALESCE(MAX(id), 1) FROM {t})); END $$;")
    sql.append("COMMIT;")
    with open(os.path.join(a.out, "postgres_seed.sql"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(sql) + "\n")

    # --- Auth : le mot de passe est passé au chargement (psql -v demo_password=...), jamais écrit ici
    auth = [
        "-- Fragrancia — rôles et comptes de démonstration.",
        "-- Chargement : psql -v demo_password=\"$DEMO_PASSWORD\" -f auth_seed.sql",
        "-- Le mot de passe est haché en bcrypt par PostgreSQL (extension pgcrypto), il n'est jamais stocké en clair.",
        "BEGIN;",
        "CREATE EXTENSION IF NOT EXISTS pgcrypto;",
        "TRUNCATE auth.user_roles, auth.users, auth.roles RESTART IDENTITY CASCADE;",
        insert_sql("auth.roles", ["id", "name", "description"], [(i + 1, n, d) for i, (n, d) in enumerate(ROLES)]),
    ]
    role_id = {n: i + 1 for i, (n, _) in enumerate(ROLES)}
    for i, (email, role) in enumerate(DEMO_USERS):
        auth.append(f"INSERT INTO auth.users (id, email, password_hash, is_active, created_at) VALUES "
                    f"({i + 1}, {sql_str(email)}, crypt(:'demo_password', gen_salt('bf', 10)), TRUE, now());")
        auth.append(f"INSERT INTO auth.user_roles (user_id, role_id) VALUES ({i + 1}, {role_id[role]});")
    auth += ["DO $$ BEGIN PERFORM setval(pg_get_serial_sequence('auth.users', 'id'), (SELECT MAX(id) FROM auth.users)); END $$;",
             "DO $$ BEGIN PERFORM setval(pg_get_serial_sequence('auth.roles', 'id'), (SELECT MAX(id) FROM auth.roles)); END $$;",
             "COMMIT;"]
    with open(os.path.join(a.out, "auth_seed.sql"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(auth) + "\n")

    # --- Rapport
    fill = {w[1]: per_wh.get(w[0], 0) / w[2] for w in warehouses}
    status_counts = orders["status"].value_counts().to_dict()
    report = f"""# Rapport de génération des données Fragrancia

Généré le {end:%Y-%m-%d %H:%M} UTC avec `seed.py` (graine {a.seed}).

| Table / collection | Lignes | Origine |
|---|---|---|
| MongoDB `market.catalog` | {len(docs)} | Parfumo (réel) : nom, marque, année, accords, notes, parfumeurs, popularité. Prix : {'eBay (médiane €/ml par marque) pour ' + str((cat.price_source == 'ebay_brand_median').sum()) + ' produits, règle pour les autres' if ebay else 'règle (catégorie × niveau de marque × note)'} |
| `orders.customers` | {len(customers)} | {'Clients réels Olist (customer_unique_id)' if orders_src == 'olist' else 'Générés'} ; noms et emails générés (@example.com) |
| `orders.orders` | {len(o_rows)} | {'Olist, catégories ' + a.olist_categories + ', dates décalées pour finir le ' + f'{end:%Y-%m-%d}' if orders_src == 'olist' else f'Générées sur {a.days} jours (pics midi et soir, week-end, novembre-décembre)'} |
| `orders.order_items` | {len(l_rows)} | Produits du catalogue, prix du catalogue |
| `payments.payments` | {len(p_rows)} | Déduits du statut des commandes ; refus au-delà de 500 € |
| `inventory.warehouses` | {len(warehouses)} | Générés (capacité calculée pour un taux de remplissage cible) |
| `inventory.stock` | {len(stock)} | Généré : proportionnel aux ventes des 30 derniers jours et à la popularité ; ~2 % en rupture, ~4 % critiques |
| `auth.*` | {len(ROLES)} rôles, {len(DEMO_USERS)} comptes | Comptes de démonstration |

**Statuts des commandes :** {', '.join(f'{k} {v}' for k, v in sorted(status_counts.items()))}

**Remplissage des entrepôts :** {', '.join(f'{k} {v:.0%}' for k, v in fill.items())}

**Annonces eBay exploitées :** {ebay_rows} · **Marques avec prix eBay :** {len(ebay)}
"""
    with open(os.path.join(a.out, "seed_report.md"), "w", encoding="utf-8") as fh:
        fh.write(report)
    print(report)


if __name__ == "__main__":
    main()
