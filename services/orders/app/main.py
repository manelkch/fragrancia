from fastapi import FastAPI

from app.routers import orders

app = FastAPI(title="Fragrancia - Service Commandes", version="1.0.0")
app.include_router(orders.router)