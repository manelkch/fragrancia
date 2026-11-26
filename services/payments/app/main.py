from fastapi import FastAPI

from app.routers import payments

app = FastAPI(title="Fragrancia - Service Paiement", version="1.0.0")
app.include_router(payments.router)