"""Générateur de trafic pour la démo du volet 4.

Les COMMANDES passent par la vraie API (gateway -> Commandes -> Stock -> Paiement) : les chiffres affichés viennent
des bases et de Kafka, pas d'un script. Seule la NAVIGATION (produits vus, ajouts au panier) est simulée et envoyée
directement dans Kafka, car aucun écran ne la produit encore (ADR-009).

Scénarios (python -m fragrancia_realtime.simulator <scénario> [options]) :
  traffic  trafic normal : sessions de navigation, une partie finit en commande, une partie est abandonnée
  spike    pic de commandes (soldes) pendant une minute               -> alerte ORDER_SPIKE
  fraud    commandes de plus de 500 € refusées par le paiement         -> alerte PAYMENT_FAILURES
  rush     commandes répétées d'un même produit jusqu'à la rupture     -> alerte STOCK_LOW
  carts    paniers remplis puis abandonnés (sans API)                  -> alerte ABANDONED_CART
  dirty    messages non conformes et doublons dans Kafka (sans API)    -> rejets et dédoublonnage
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import uuid
from dataclasses import dataclass

from fragrancia_realtime.events import TOPIC_CARTS, TOPIC_ORDERS, TOPIC_STOCK
from fragrancia_realtime.kafka_admin import ensure_topics

PAYMENT_LIMIT_CENTS = 50_000          # le paiement simulé refuse au-delà de 500 €


def utc_now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class Product:
    product_id: int
    price_cents: int
    stock: int | None


# ------------------------------------------------------------------ API (via la gateway)

class Api:
    def __init__(self, base_url: str, email: str, password: str):
        import httpx
        self.http = httpx.Client(base_url=base_url, timeout=10)
        self.email, self.password = email, password
        self.token, self.token_at = None, 0.0

    def _headers(self) -> dict:
        if self.token is None or time.monotonic() - self.token_at > 13 * 60:  # jeton valable 15 min
            r = self.http.post("/v1/auth/login", json={"email": self.email, "password": self.password})
            if r.status_code != 200:
                sys.exit(f"Connexion refusée pour {self.email} ({r.status_code}) : vérifier DEMO_PASSWORD")
            self.token, self.token_at = r.json()["access_token"], time.monotonic()
        return {"Authorization": f"Bearer {self.token}"}

    def products(self, wanted: int = 300, page_size: int = 25, with_stock: bool = False) -> list[Product]:
        """Produits actifs avec leur prix (et leur stock si with_stock). Le champ stock fait appeler le service
        Stock produit par produit : on ne le demande que pour `rush`, sinon ce chargement charge tout le poste
        (mesuré : le job Spark prenait jusqu'à 50 s de retard pendant ce chargement). Petites pages, délai long
        et nouvel essai, pour ne pas échouer quand la plateforme est déjà occupée."""
        import httpx

        fields = "productId priceCents stock" if with_stock else "productId priceCents"
        query = ("query($o: Int!, $l: Int!) { products(status: active, limit: $l, offset: $o) "
                 "{ " + fields + " } }")
        out: list[Product] = []
        offset = 0
        while len(out) < wanted:
            for attempt in range(3):
                try:
                    r = self.http.post("/v1/graphql", headers=self._headers(), timeout=60,
                                       json={"query": query, "variables": {"o": offset, "l": page_size}})
                    r.raise_for_status()
                    break
                except (httpx.TimeoutException, httpx.HTTPStatusError):
                    if attempt == 2:
                        raise
                    time.sleep(2)
            items = r.json()["data"]["products"]
            out += [Product(p["productId"], p["priceCents"], p.get("stock")) for p in items]
            offset += page_size
            if len(items) < page_size:
                break
        return out

    def order(self, customer_id: int, items: list[tuple[int, int]]) -> tuple[int, str | None]:
        r = self.http.post("/v1/orders", headers={**self._headers(), "Idempotency-Key": str(uuid.uuid4())},
                           json={"customer_id": customer_id,
                                 "items": [{"product_id": p, "quantity": q} for p, q in items]})
        status = r.json().get("status") if r.headers.get("content-type", "").startswith("application/json") else None
        return r.status_code, status


# ------------------------------------------------------------------ Kafka (navigation simulée)

class Events:
    def __init__(self, bootstrap: str):
        from confluent_kafka import Producer
        ensure_topics(bootstrap)
        self.p = Producer({"bootstrap.servers": bootstrap, "enable.idempotence": True, "acks": "all"})

    def send(self, topic: str, key: str, value: str | dict) -> None:
        self.p.produce(topic, key=key.encode(), value=(value if isinstance(value, str) else json.dumps(value)).encode())
        self.p.poll(0)

    def cart(self, event_type: str, session: str, customer: int | None, product: Product | None = None,
             quantity: int = 1) -> dict:
        ev = {"event_id": str(uuid.uuid4()), "event_type": event_type, "session_id": session,
              "customer_id": customer, "product_id": product.product_id if product else None,
              "quantity": quantity if product else None,
              "unit_price_cents": product.price_cents if product else None, "event_time": utc_now_iso()}
        self.send(TOPIC_CARTS, session, ev)
        return ev

    def flush(self) -> None:
        self.p.flush(10)


# ------------------------------------------------------------------ scénarios

class Simulator:
    def __init__(self, api: Api | None, events: Events, rng: random.Random, customers: int,
                 with_stock: bool = False):
        self.api, self.ev, self.rng, self.customers = api, events, rng, customers
        self.catalog = api.products(with_stock=with_stock) if api else []
        self.stats: dict[str, int] = {}

    def _count(self, key: str) -> None:
        self.stats[key] = self.stats.get(key, 0) + 1

    def _basket(self, max_total: int | None = None, min_total: int | None = None) -> list[Product]:
        pool = [p for p in self.catalog if p.stock is None or p.stock > 3]
        for _ in range(50):
            items = self.rng.sample(pool, self.rng.randint(1, 3))
            total = sum(p.price_cents for p in items)
            if (max_total is None or total <= max_total) and (min_total is None or total > min_total):
                return items
        return [min(pool, key=lambda p: p.price_cents)] if max_total else sorted(pool, key=lambda p: -p.price_cents)[:3]

    def session(self, abandon: bool, max_total: int | None = 25_000,
                min_total: int | None = None) -> None:
        """Une visite : produits vus, ajouts au panier, puis commande via l'API (ou abandon).
        Paniers ordinaires sous 250 € : les abandons du trafic normal restent sous le seuil de l'alerte (300 €),
        seuls les scénarios `carts` (au-dessus) et `fraud` (plus de 500 €) produisent des paniers exceptionnels."""
        sid, customer = f"s-{uuid.uuid4().hex[:12]}", self.rng.randint(1, self.customers)
        basket = self._basket(max_total, min_total)
        for p in self.rng.sample(self.catalog, min(len(self.catalog), self.rng.randint(1, 4))):
            self.ev.cart("PRODUCT_VIEWED", sid, customer, p)
        for p in basket:
            self.ev.cart("CART_ITEM_ADDED", sid, customer, p)
        if abandon or self.api is None:
            self._count("paniers abandonnés")
            return
        code, status = self.api.order(customer, [(p.product_id, 1) for p in basket])
        self._count(f"HTTP {code} {status or ''}".strip())
        if code in (200, 201):
            self.ev.cart("CHECKOUT_COMPLETED", sid, customer)

    def run_rate(self, duration: float, rate: float, fn, workers: int = 1) -> None:
        """Appelle fn() `rate` fois par seconde pendant `duration` s, réparti sur `workers` fils (pics de charge)."""
        import threading

        end = time.monotonic() + duration

        def loop(per_worker: float) -> None:
            nxt = time.monotonic()
            while time.monotonic() < end:
                try:
                    fn()
                except Exception as exc:  # une commande en erreur n'arrête pas la démo
                    self._count(f"erreur {type(exc).__name__}")
                nxt += 1.0 / per_worker
                time.sleep(max(0.0, nxt - time.monotonic()))

        threads = [threading.Thread(target=loop, args=(rate / workers,), daemon=True) for _ in range(workers)]
        for t in threads:
            t.start()
        while any(t.is_alive() for t in threads):
            time.sleep(5)
            print(f"  {self.stats}", flush=True)

    def traffic(self, duration: float, rate: float, abandon: float, workers: int = 1) -> None:
        self.run_rate(duration, rate, lambda: self.session(abandon=self.rng.random() < abandon), workers)

    def fraud(self, count: int) -> None:
        for _ in range(count):  # paniers de plus de 500 € : le paiement refuse
            self.session(abandon=False, max_total=None, min_total=PAYMENT_LIMIT_CENTS)

    def rush(self, product_id: int | None, rate: float, max_orders: int) -> None:
        if product_id is None:  # un produit avec un peu de stock (8 à 40) : alerte d'abord, rupture ensuite
            candidates = [p for p in self.catalog if p.stock and p.price_cents < PAYMENT_LIMIT_CENTS]
            some = [p for p in candidates if 8 <= p.stock <= 40]
            product_id = min(some or candidates, key=lambda p: p.stock).product_id
        target = next((p for p in self.catalog if p.product_id == product_id), None)
        print(f"Rush sur le produit {product_id} (stock {target.stock if target else '?'})", flush=True)
        for _ in range(max_orders):
            code, status = self.api.order(self.rng.randint(1, self.customers), [(product_id, 1)])
            self._count(f"HTTP {code} {status or ''}".strip())
            if status == "CANCELLED":
                print("  stock épuisé : commande annulée (rupture)", flush=True)
                break
            time.sleep(1.0 / rate)

    def carts(self, count: int) -> None:
        for _ in range(count):  # paniers de plus de 300 € jamais commandés (seuil de l'alerte)
            self.session(abandon=True, max_total=None, min_total=30_000)

    def dirty(self) -> None:
        good = {"event_id": str(uuid.uuid4()), "event_type": "CART_ITEM_ADDED", "session_id": "s-dirty",
                "customer_id": 1, "product_id": 1, "quantity": 1, "unit_price_cents": 1000, "event_time": utc_now_iso()}
        for _ in range(3):  # le même événement trois fois : compté une seule fois
            self.ev.send(TOPIC_CARTS, "s-dirty", good)
        self.ev.send(TOPIC_ORDERS, "1", "{ce n'est pas du json")
        self.ev.send(TOPIC_ORDERS, "1", {"event_id": str(uuid.uuid4()), "event_type": "ORDER_TELEPORTED",
                                         "order_id": 1, "total_cents": 10, "event_time": utc_now_iso()})
        self.ev.send(TOPIC_STOCK, "1", {"event_id": str(uuid.uuid4()), "event_type": "RESERVED", "product_id": 1,
                                        "warehouse_id": 1, "quantity_delta": -1, "event_time": "hier soir"})
        self.ev.send(TOPIC_CARTS, "s-x", {"event_type": "PRODUCT_VIEWED", "session_id": "s-x",
                                          "event_time": utc_now_iso()})
        self.stats = {"doublons envoyés": 2, "messages non conformes": 4}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario", choices=["traffic", "spike", "fraud", "rush", "carts", "dirty"])
    ap.add_argument("--duration", type=float, default=300, help="secondes (traffic, spike)")
    ap.add_argument("--rate", type=float, default=None, help="commandes par seconde")
    ap.add_argument("--abandon", type=float, default=0.2, help="part des visites abandonnées (traffic)")
    ap.add_argument("--count", type=int, default=10, help="nombre de commandes ou de paniers (fraud, carts)")
    ap.add_argument("--product", type=int, default=None, help="produit visé (rush)")
    ap.add_argument("--seed", type=int, default=None)
    a = ap.parse_args(argv)

    rng = random.Random(a.seed)
    events = Events(os.getenv("KAFKA_BOOTSTRAP", "kafka:9092"))
    needs_api = a.scenario not in ("dirty",)
    api = Api(os.getenv("GATEWAY_URL", "http://gateway:80"), os.getenv("SIMULATOR_EMAIL", "admin@fragrancia.test"),
              os.environ.get("DEMO_PASSWORD", "")) if needs_api else None
    sim = Simulator(api, events, rng, int(os.getenv("N_CUSTOMERS", "3000")), with_stock=a.scenario == "rush")
    if api:
        print(f"{len(sim.catalog)} produits actifs chargés depuis le catalogue (GraphQL)", flush=True)

    if a.scenario == "traffic":
        sim.traffic(a.duration, a.rate or 2, a.abandon)
    elif a.scenario == "spike":
        sim.traffic(min(a.duration, 70), a.rate or 12, 0.0, workers=8)
    elif a.scenario == "fraud":
        sim.fraud(a.count if a.count != 10 else 15)
    elif a.scenario == "rush":
        sim.rush(a.product, a.rate or 0.5, a.count if a.count != 10 else 200)
    elif a.scenario == "carts":
        sim.carts(a.count)
    else:
        sim.dirty()
    events.flush()
    print(f"Terminé : {sim.stats}", flush=True)


if __name__ == "__main__":
    main()
