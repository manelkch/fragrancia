from fastapi import APIRouter, Depends, Query
from fragrancia_common.security import require_roles

from app.schemas.dashboard import Summary
from app.services import dashboard_service as svc

router = APIRouter(prefix="/v1/dashboard", tags=["dashboard"])

# Mêmes rôles que GET /v1/dashboard/summary (matrice des droits) : admin, catalog_manager, analyst, logistics.
# /summary (service Commandes) donne les chiffres d'un jour depuis la base ; /live, ceux calculés en continu
# depuis Kafka par le job Spark, avec les alertes en direct (volet 4).
CAN_READ = Depends(require_roles("admin", "catalog_manager", "analyst", "logistics"))


@router.get("/live", response_model=Summary, dependencies=[CAN_READ])
def get_live(
    alerts_limit: int = Query(20, ge=1, le=100),
    low_stock_limit: int = Query(10, ge=1, le=100),
):
    return svc.get_summary(alerts_limit, low_stock_limit)
