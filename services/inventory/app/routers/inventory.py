from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from fragrancia_common.security import require_roles

from app.exceptions import StockNotFound, WarehouseNotFound
from app.schemas.inventory import StockItem, StockUpdate
from app.services import stock_service as svc

router = APIRouter(prefix="/v1/inventory", tags=["inventory"])


# Lire un stock : absent de la matrice, déduit des consignes (« lire les stocks » pour ces rôles).
@router.get(
    "/{product_id}", response_model=StockItem,
    dependencies=[Depends(require_roles("admin", "catalog_manager", "analyst", "logistics", "service_account"))],
)
def get_stock(product_id: int = Path(ge=1)):
    try:
        return svc.get_stock(product_id)
    except StockNotFound:
        raise HTTPException(status_code=404, detail="Aucun stock pour ce produit")


@router.put(
    "/{product_id}", response_model=StockItem, status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles("admin", "logistics", "service_account"))],
)
def update_stock(body: StockUpdate, response: Response, product_id: int = Path(ge=1)):
    try:
        stock, created = svc.update_stock(product_id, body.warehouse_id, body.quantity)
        if not created:
            response.status_code = status.HTTP_200_OK
        return stock
    except WarehouseNotFound:
        raise HTTPException(status_code=422, detail="Entrepôt inconnu")
    