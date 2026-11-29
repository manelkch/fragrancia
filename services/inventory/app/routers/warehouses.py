from fastapi import APIRouter

from app.schemas.inventory import Warehouse
from app.services import warehouse_service as svc

router = APIRouter(prefix="/v1/warehouses", tags=["warehouses"])


@router.get("", response_model=list[Warehouse])
def list_warehouses():
    return svc.list_warehouses()