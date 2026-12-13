import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from fragrancia_common.security import require_roles

from app.exceptions import LakeUnavailable
from app.schemas.dashboard import Summary, WarehouseFillRates
from app.services import dashboard_service as svc
from app.services import lake_service

log = logging.getLogger("fragrancia.dashboard")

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


# Mêmes rôles que GET /v1/warehouses (service Stock) : le même écran garde les mêmes droits, quelle que soit la source.
CAN_READ_WAREHOUSES = Depends(require_roles("admin", "analyst", "logistics"))


@router.get("/warehouses", response_model=WarehouseFillRates, dependencies=[CAN_READ_WAREHOUSES])
def get_warehouses():
    try:
        return lake_service.get_warehouse_fill_rates()
    except LakeUnavailable as exc:
        log.warning("Data Lake indisponible : %s", exc)   # le détail technique reste dans les logs
        raise HTTPException(503, "Data Lake indisponible (lake-stream lancé ?)") from exc
