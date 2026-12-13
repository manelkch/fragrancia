from fastapi import FastAPI
from fragrancia_common.observability import setup_observability

from app.routers import dashboard, health

app = FastAPI(title="Fragrancia - Service Dashboard", version="1.0.0")
setup_observability(app, "dashboard")
app.include_router(dashboard.router)
app.include_router(health.router)
