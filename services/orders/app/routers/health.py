from fastapi import APIRouter

from app.clients import resilience
from app.schemas.order import Health

# Sans jeton : interrogée par la gateway et par Prometheus (étapes 7 et 8). Ne révèle aucune donnée métier.
router = APIRouter(tags=["health"])


@router.get("/health", response_model=Health)
def get_health():
    return resilience.health()
