from fastapi import FastAPI
from fragrancia_common.observability import setup_observability

from app.routers import graphql

app = FastAPI(title="Fragrancia - Service Catalogue (GraphQL)", version="1.0.0")
setup_observability(app, "catalog")
app.include_router(graphql.router, prefix="/v1/graphql")
