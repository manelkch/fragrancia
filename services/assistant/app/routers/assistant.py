from fastapi import APIRouter, Depends, HTTPException, Request
from fragrancia_common.security import require_roles

from app.exceptions import IndexNotReady, ServiceUnavailable
from app.schemas.assistant import AskRequest, AskResponse, IndexStatus
from app.services import assistant_service as svc

router = APIRouter(prefix="/v1/assistant", tags=["assistant"])

# Outil de l'équipe marketing (rôle analyst, « BI et marketing ») ; admin pour administrer et faire la démo.
# Reconstruire l'index est une opération technique : admin seulement (analyst est en lecture seule).
CAN_ASK = Depends(require_roles("admin", "analyst"))
CAN_INDEX = Depends(require_roles("admin"))


def _unavailable(e: ServiceUnavailable) -> HTTPException:
    return HTTPException(status_code=503, detail=f"Le service {e.args[0]} ne répond pas, réessayez plus tard")


@router.post("/ask", response_model=AskResponse, dependencies=[CAN_ASK])
def ask(body: AskRequest, request: Request):
    fmt = getattr(body.format, "value", body.format) or "selection"
    min_stock = 1 if body.min_stock is None else body.min_stock
    try:
        return svc.ask(body.question.strip(), body.max_price_cents, body.category, min_stock, fmt, body.top_k or 5,
                       request.headers["authorization"])
    except IndexNotReady:
        raise HTTPException(status_code=409, detail="L'index n'est pas encore construit : POST /v1/assistant/index")
    except ServiceUnavailable as e:
        raise _unavailable(e)


@router.get("/index", response_model=IndexStatus, dependencies=[CAN_ASK])
def get_index_status():
    return svc.index_status()


@router.post("/index", response_model=IndexStatus, dependencies=[CAN_INDEX])
def build_index(request: Request):
    try:
        # Le jeton de la personne qui lance l'indexation sert à lire le catalogue (moindre privilège).
        return svc.build_index(request.headers["authorization"])
    except ServiceUnavailable as e:
        raise _unavailable(e)
