import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fragrancia_common.observability import setup_observability

from app.clients import llm
from app.routers import assistant


def _warm_up() -> None:
    """Charge le modèle d'embeddings local dès le démarrage (≈ 1 min sur CPU) : la 1re question n'attend pas."""
    try:
        llm.embed(["échauffement"])
    except Exception:
        pass  # sans réseau au démarrage, le modèle sera chargé à la première question


@asynccontextmanager
async def lifespan(app: FastAPI):
    threading.Thread(target=_warm_up, daemon=True).start()
    yield


app = FastAPI(title="Fragrancia - Service Assistant (RAG)", version="1.0.0", lifespan=lifespan)
setup_observability(app, "assistant")
app.include_router(assistant.router)
