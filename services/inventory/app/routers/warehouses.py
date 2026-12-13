from fastapi import APIRouter, Depends
from fragrancia_common.security import require_roles

from app.schemas.inventory import Warehouse
from app.services import warehouse_service as svc

router = APIRouter(prefix="/v1/warehouses", tags=["warehouses"])


@router.get(
    "", response_model=list[Warehouse],
    dependencies=[Depends(require_roles("admin", "analyst", "logistics"))],
)
def list_warehouses():
    return svc.list_warehouses()