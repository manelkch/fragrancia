from fastapi import FastAPI
from fragrancia_common.observability import setup_observability

from app.routers import dashboard, health, navigation, orders

app = FastAPI(title="Fragrancia - Service Commandes", version="1.0.0")
setup_observability(app, "orders")
app.include_router(orders.router)
app.include_router(health.router)
app.include_router(dashboard.router)
app.include_router(navigation.router)
