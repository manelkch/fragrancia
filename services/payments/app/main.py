from fastapi import FastAPI
from fragrancia_common.observability import setup_observability

from app.routers import payments

app = FastAPI(title="Fragrancia - Service Paiement", version="1.0.0")
setup_observability(app, "payments")
app.include_router(payments.router)
