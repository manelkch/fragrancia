from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class Kpis(BaseModel):
    orders: int
    orders_paid: int
    revenue_cents: int
    average_basket_cents: int | None
    payment_failed: int
    orders_cancelled: int
    abandoned_carts: int
    stockout_rate_pct: float


class HourPoint(BaseModel):
    hour: datetime
    orders: int
    revenue_cents: int


class LowStock(BaseModel):
    product_id: int
    warehouse_id: int
    quantity: int
    units_per_minute: float
    minutes_to_stockout: float | None


class Alert(BaseModel):
    id: str
    type: Literal["STOCK_LOW", "PAYMENT_FAILURES", "ORDER_SPIKE", "ABANDONED_CART"]
    severity: Literal["info", "warning", "critical"]
    entity: str
    message: str
    value: float | None
    event_time: datetime
    detected_at: datetime


class Summary(BaseModel):
    generated_at: datetime
    day: date
    timezone: str
    freshness_seconds: float | None
    kpis: Kpis
    orders_per_hour: list[HourPoint]
    low_stock: list[LowStock]
    alerts: list[Alert]


class Health(BaseModel):
    status: Literal["ok", "degraded"]


# Onglet Logistique : taux de remplissage lus dans le Data Lake (contracts/dashboard.yaml).
class WarehouseFill(BaseModel):
    warehouse_id: int
    name: str
    capacity_units: int
    units_in_stock: int
    fill_rate_pct: float
    alert: bool
    status: Literal["normal", "saturation proche"]
    events_applied: int | None = None
    last_event_time: datetime | None = None


class WarehouseFillRates(BaseModel):
    source: Literal["lake"]
    table: str | None = None
    computed_at: datetime
    warehouses: list[WarehouseFill]
