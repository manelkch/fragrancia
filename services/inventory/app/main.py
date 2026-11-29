from fastapi import FastAPI

from app.routers import inventory, reservations, warehouses

app = FastAPI(title="Fragrancia - Service Stock", version="1.0.0")
app.include_router(warehouses.router)
app.include_router(inventory.router)
app.include_router(reservations.router)