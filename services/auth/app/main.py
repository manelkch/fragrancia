from fastapi import FastAPI

from app.routers import admin, auth

app = FastAPI(title="Fragrancia - Service Auth", version="1.0.0")
app.include_router(auth.router)
app.include_router(admin.router)
