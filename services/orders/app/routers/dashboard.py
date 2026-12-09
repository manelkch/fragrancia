from datetime import date

from fastapi import APIRouter, Depends, Query
from fragrancia_common.security import require_roles

from app.schemas.order import DashboardSummary
from app.services import dashboard_service as svc

router = APIRouter(prefix="/v1/dashboard", tags=["dashboard"])


# Matrice des droits : GET /v1/dashboard/summary pour admin, catalog_manager, analyst, logistics.
@router.get(
    "/summary", response_model=DashboardSummary,
    dependencies=[Depends(require_roles("admin", "catalog_manager", "analyst", "logistics"))],
)
def get_summary(day: date | None = Query(None)):
    return svc.summary(day)
