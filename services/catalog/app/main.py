from fastapi import FastAPI

from app.routers import graphql

app = FastAPI(title="Fragrancia - Service Catalogue (GraphQL)", version="1.0.0")
app.include_router(graphql.router, prefix="/v1/graphql")
