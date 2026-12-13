from fastapi import FastAPI
from fragrancia_common.observability import setup_observability

from app.routers import inventory, reservations, warehouses

app = FastAPI(title="Fragrancia - Service Stock", version="1.0.0")
setup_observability(app, "inventory")
app.include_router(warehouses.router)
app.include_router(inventory.router)
app.include_router(reservations.router)
