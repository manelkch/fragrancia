"""Réglages du temps réel, tous modifiables par variable d'environnement (docker-compose.yml).

Les valeurs par défaut suivent le tableau « Streaming et rôles » de l'énoncé (voir ADR-009) :
  logistique (stock)  : fenêtre glissante d'une minute, lot toutes les secondes  -> latence p95 < 5 s
  ventes / paiements  : fenêtre d'une minute, lot toutes les secondes            -> échec de paiement p99 < 2 s visé
                        (5 s suffiraient pour la fraîcheur < 60 s de l'analyste : mesuré 3,7 s de délai)
  paniers             : fenêtre de session de 30 min (raccourcie pour la démo)
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def _float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


@dataclass(frozen=True)
class Settings:
    kafka_bootstrap: str = field(default_factory=lambda: _env("KAFKA_BOOTSTRAP", "kafka:9092"))
    kafka_partitions: int = field(default_factory=lambda: _int("KAFKA_PARTITIONS", 3))
    checkpoint_dir: str = field(default_factory=lambda: _env("CHECKPOINT_DIR", "/checkpoints/realtime"))
    starting_offsets: str = field(default_factory=lambda: _env("STARTING_OFFSETS", "earliest"))
    # Au plus 500 messages par micro-lot et par flux (500 msg/s pour le stock, 25 fois le pic de la démo) :
    # après une panne, le retard est rattrapé en plusieurs lots, et le lag redescend visiblement dans Grafana.
    max_offsets_per_trigger: int = field(default_factory=lambda: _int("MAX_OFFSETS_PER_TRIGGER", 500))

    # Déclencheurs (micro-lots) par flux. Les quatre flux se partagent les cœurs du poste : paniers et rejets,
    # qui n'ont pas besoin de la seconde, passent toutes les 30 s pour laisser la place au stock (mesuré).
    trigger_stock: str = field(default_factory=lambda: _env("TRIGGER_STOCK", "1 second"))
    trigger_orders: str = field(default_factory=lambda: _env("TRIGGER_ORDERS", "1 second"))
    trigger_carts: str = field(default_factory=lambda: _env("TRIGGER_CARTS", "30 seconds"))
    trigger_rejects: str = field(default_factory=lambda: _env("TRIGGER_REJECTS", "30 seconds"))

    # Fenêtres et watermark (retard maximum accepté pour un événement)
    watermark: str = field(default_factory=lambda: _env("WATERMARK", "30 seconds"))
    order_window: str = field(default_factory=lambda: _env("ORDER_WINDOW", "1 minute"))
    stock_window: str = field(default_factory=lambda: _env("STOCK_WINDOW", "1 minute"))
    stock_slide: str = field(default_factory=lambda: _env("STOCK_SLIDE", "10 seconds"))
    cart_session_gap: str = field(default_factory=lambda: _env("CART_SESSION_GAP", "30 minutes"))

    # Seuils des alertes
    low_stock_units: int = field(default_factory=lambda: _int("ALERT_LOW_STOCK_UNITS", 5))
    stockout_horizon_minutes: float = field(default_factory=lambda: _float("ALERT_STOCKOUT_HORIZON_MINUTES", 10))
    payment_failures_min: int = field(default_factory=lambda: _int("ALERT_PAYMENT_FAILURES_MIN", 3))
    payment_failure_rate: float = field(default_factory=lambda: _float("ALERT_PAYMENT_FAILURE_RATE", 0.05))
    spike_min_orders: int = field(default_factory=lambda: _int("ALERT_SPIKE_MIN_ORDERS", 20))
    spike_factor: float = field(default_factory=lambda: _float("ALERT_SPIKE_FACTOR", 3))
    spike_baseline_windows: int = field(default_factory=lambda: _int("ALERT_SPIKE_BASELINE_WINDOWS", 15))
    abandoned_cart_min_cents: int = field(default_factory=lambda: _int("ALERT_ABANDONED_CART_MIN_CENTS", 30000))

    # Base PostgreSQL (rôle realtime_svc : schéma realtime uniquement)
    pg_host: str = field(default_factory=lambda: _env("POSTGRES_HOST", "postgres"))
    pg_port: int = field(default_factory=lambda: _int("POSTGRES_PORT", 5432))
    pg_db: str = field(default_factory=lambda: _env("POSTGRES_DB", "fragrancia"))
    pg_user: str = field(default_factory=lambda: _env("POSTGRES_USER", "realtime_svc"))
    pg_password: str = field(default_factory=lambda: _env("POSTGRES_PASSWORD", ""))

    metrics_port: int = field(default_factory=lambda: _int("METRICS_PORT", 9108))

    def pg_dsn(self) -> dict:
        return {"host": self.pg_host, "port": self.pg_port, "dbname": self.pg_db,
                "user": self.pg_user, "password": self.pg_password}
