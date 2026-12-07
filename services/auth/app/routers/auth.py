from fastapi import APIRouter, Depends, HTTPException, Response
from fragrancia_common.security import TOKEN_TTL_SECONDS, current_user

from app.exceptions import InvalidCredentials, UserNotFound
from app.schemas.auth import LoginRequest, Token, User
from app.services import auth_service as svc

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/login", response_model=Token)
def login(body: LoginRequest):
    try:
        token = svc.login(body.email, body.password)
    except InvalidCredentials:
        raise HTTPException(
            status_code=401, detail="Identifiants invalides", headers={"WWW-Authenticate": "Bearer"}
        )
    return {"access_token": token, "token_type": "bearer", "expires_in": TOKEN_TTL_SECONDS}


@router.get("/me", response_model=User)
def get_me(claims: dict = Depends(current_user)):
    try:
        return svc.get_user(int(claims["sub"]))
    except UserNotFound:
        raise HTTPException(status_code=401, detail="Utilisateur du jeton introuvable")


@router.get("/verify", dependencies=[Depends(current_user)])
def verify_token():
    return Response(status_code=200)
