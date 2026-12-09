from fastapi import APIRouter, Depends, Query
from fragrancia_common.security import require_roles

from app.schemas.dashboard import Summary
from app.services import dashboard_service as svc

router = APIRouter(prefix="/v1/dashboard", tags=["dashboard"])

# Matrice des droits : GET /v1/dashboard/summary -> admin, catalog_manager, analyst, logistics (pas service_account).
CAN_READ = Depends(require_roles("admin", "catalog_manager", "analyst", "logistics"))


@router.get("/summary", response_model=Summary, dependencies=[CAN_READ])
def get_summary(
    alerts_limit: int = Query(20, ge=1, le=100),
    low_stock_limit: int = Query(10, ge=1, le=100),
):
    return svc.get_summary(alerts_limit, low_stock_limit)
