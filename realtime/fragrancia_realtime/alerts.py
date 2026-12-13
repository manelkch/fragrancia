"""Règles d'alerte, en Python pur (testables sans Spark ni base). Entrée : les lignes agrégées d'un micro-lot.

Chaque alerte a un identifiant calculé (type + objet + période) : si Spark rejoue un lot après une panne,
la même alerte est réécrite, jamais dupliquée. Une alerte déjà levée est mise à jour (valeur, message)
tant que la situation dure dans la même période.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from fragrancia_realtime.config import Settings


@dataclass(frozen=True)
class Alert:
    alert_id: str
    alert_type: str
    severity: str
    entity: str
    message: str
    value: float | None
    event_time: datetime


def _hour(ts: datetime) -> str:
    return ts.strftime("%Y%m%dT%H")


def _euros(cents: int) -> str:
    return f"{cents / 100:,.2f} €".replace(",", " ").replace(".", ",")


def _current_windows(rows: list[dict]) -> dict[int, dict]:
    """Par produit, la fenêtre glissante qui représente « la dernière minute » : parmi celles qui contiennent le
    dernier événement du produit, celle qui finit le plus tôt (elle couvre la minute écoulée, pas l'avenir)."""
    last: dict[int, datetime] = {}
    for r in rows:
        last[r["product_id"]] = max(last.get(r["product_id"], r["last_event_time"]), r["last_event_time"])
    best: dict[int, dict] = {}
    for r in rows:
        t = last[r["product_id"]]
        if not (r["window_start"] <= t < r["window_end"]):
            continue
        cur = best.get(r["product_id"])
        if cur is None or r["window_end"] < cur["window_end"]:
            best[r["product_id"]] = r
    return best


def stock_alerts(rows: list[dict], s: Settings) -> list[Alert]:
    """Rupture de stock proche : stock restant sous le seuil, ou épuisé avant l'horizon au rythme de la dernière
    minute. Une alerte par produit et par heure (mise à jour tant que la situation dure)."""
    latest = _current_windows(rows)
    alerts = []
    for pid, r in sorted(latest.items()):
        qty, per_min = r["quantity_after"], r["units_out"]  # la fenêtre dure une minute : unités sorties / min
        if qty is None:
            continue
        minutes_left = qty / per_min if per_min > 0 else math.inf
        if qty > s.low_stock_units and minutes_left > s.stockout_horizon_minutes:
            continue
        if qty == 0:
            severity, text = "critical", "en rupture"
        elif math.isfinite(minutes_left):
            severity, text = "warning", f"plus que {qty} unité(s), rupture estimée dans {minutes_left:.0f} min"
        else:
            severity, text = "warning", f"plus que {qty} unité(s)"
        alerts.append(Alert(
            alert_id=f"STOCK_LOW:{pid}:{_hour(r['last_event_time'])}", alert_type="STOCK_LOW", severity=severity,
            entity=f"product:{pid}", message=f"Produit {pid} (entrepôt {r['warehouse_id']}) : {text}",
            value=float(qty), event_time=r["last_event_time"]))
    return alerts


def order_alerts(rows: list[dict], baseline: dict[datetime, float], s: Settings) -> list[Alert]:
    """Pic d'échecs de paiement (fraude possible) et pic de commandes, par fenêtre d'une minute.
    baseline[window_start] = moyenne des commandes par minute sur les fenêtres précédentes ; absente tant qu'il
    n'y a pas assez d'historique (pas d'alerte de pic au démarrage de la plateforme)."""
    alerts = []
    for r in rows:
        start = r["window_start"]
        failed, paid = r["payment_failed"], r["orders_paid"]
        rate = failed / (failed + paid) if failed + paid else 0.0
        if failed >= s.payment_failures_min and rate >= s.payment_failure_rate:
            alerts.append(Alert(
                alert_id=f"PAYMENT_FAILURES:{start:%Y%m%dT%H%M}", alert_type="PAYMENT_FAILURES",
                severity="critical" if rate >= 0.2 else "warning", entity="payments",
                message=f"{failed} paiements refusés en 1 min ({rate:.0%} des paiements) : fraude possible",
                value=float(failed), event_time=r["last_event_time"]))
        created, base = r["orders_created"], baseline.get(start)
        if base is not None and created >= s.spike_min_orders and created >= s.spike_factor * max(base, 1.0):
            alerts.append(Alert(
                alert_id=f"ORDER_SPIKE:{start:%Y%m%dT%H%M}", alert_type="ORDER_SPIKE", severity="warning",
                entity="orders", message=f"Pic de commandes : {created} en 1 min ({created / max(base, 1.0):.1f} fois la normale)",
                value=float(created), event_time=r["last_event_time"]))
    return alerts


def cart_alerts(rows: list[dict], s: Settings) -> list[Alert]:
    """Panier abandonné d'une valeur importante (session close sans commande)."""
    return [Alert(
        alert_id=f"ABANDONED_CART:{r['session_id']}:{r['session_start']:%Y%m%dT%H%M%S}",
        alert_type="ABANDONED_CART", severity="info",
        entity=f"customer:{r['customer_id']}" if r.get("customer_id") else f"session:{r['session_id']}",
        message=f"Panier abandonné : {r['items_added']} article(s), {_euros(r['cart_value_cents'])}",
        value=float(r["cart_value_cents"]), event_time=r["session_end"])
        for r in rows if r["abandoned"] and r["cart_value_cents"] >= s.abandoned_cart_min_cents]
