from fastapi import APIRouter

from app.schemas.dashboard import Health
from app.services import dashboard_service as svc

# Sans jeton : interrogée par Prometheus et Docker. Ne révèle aucune donnée métier.
router = APIRouter(tags=["health"])


@router.get("/health", response_model=Health)
def get_health():
    return {"status": svc.health()}
