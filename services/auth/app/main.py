from fastapi import FastAPI
from fragrancia_common.observability import setup_observability

from app.routers import admin, auth

app = FastAPI(title="Fragrancia - Service Auth", version="1.0.0")
setup_observability(app, "auth")
app.include_router(auth.router)
app.include_router(admin.router)
