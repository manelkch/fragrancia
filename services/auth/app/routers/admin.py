from fastapi import APIRouter, Depends, HTTPException
from fragrancia_common.security import require_roles

from app.exceptions import EmailAlreadyUsed, UnknownRole
from app.schemas.auth import Role, User, UserCreate
from app.services import auth_service as svc

# Matrice des droits : /v1/admin/users et /v1/admin/roles réservés à admin.
router = APIRouter(prefix="/v1/admin", tags=["admin"], dependencies=[Depends(require_roles("admin"))])


@router.get("/users", response_model=list[User])
def list_users():
    return svc.list_users()


@router.post("/users", response_model=User, status_code=201)
def create_user(body: UserCreate):
    try:
        return svc.create_user(body.email, body.password, body.roles)
    except EmailAlreadyUsed:
        raise HTTPException(status_code=409, detail="Un utilisateur avec cet email existe déjà")
    except UnknownRole as e:
        raise HTTPException(status_code=422, detail=f"Rôle inconnu : {', '.join(e.args[0])}")


@router.get("/roles", response_model=list[Role])
def list_roles():
    return svc.list_roles()
