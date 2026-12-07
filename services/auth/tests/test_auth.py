import logging
import time

import jwt
from fragrancia_common.security import decode_token

from tests.conftest import TEST_PASSWORD, login


def test_login_gives_15_minute_token_with_roles(client):
    response = client.post("/v1/auth/login", json={"email": "admin@test.local", "password": TEST_PASSWORD})

    assert response.status_code == 200
    claims = decode_token(response.json()["access_token"])
    assert claims["sub"] == "1"
    assert claims["roles"] == ["admin"]
    assert claims["exp"] - claims["iat"] == 900
    assert "email" not in claims


def test_wrong_password_and_unknown_email_give_same_401(client):
    wrong = client.post("/v1/auth/login", json={"email": "admin@test.local", "password": "mauvais"})
    unknown = client.post("/v1/auth/login", json={"email": "personne@test.local", "password": "mauvais"})

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_inactive_user_cannot_login(client):
    response = client.post("/v1/auth/login", json={"email": "off@test.local", "password": TEST_PASSWORD})

    assert response.status_code == 401


def test_me_requires_token(client):
    assert client.get("/v1/auth/me").status_code == 401

    response = client.get("/v1/auth/me", headers=login(client, "analyst@test.local"))

    assert response.status_code == 200
    assert response.json()["email"] == "analyst@test.local"
    assert response.json()["roles"] == ["analyst"]


def test_verify_rejects_forged_and_expired_tokens(client):
    forged = jwt.encode({"sub": "1", "roles": ["admin"], "exp": int(time.time()) + 60}, "pas-le-bon-secret-mais-assez-long-pour-hs256")
    expired = jwt.encode(
        {"sub": "1", "roles": ["admin"], "exp": int(time.time()) - 1}, "secret-de-test-uniquement-au-moins-32-octets"
    )

    assert client.get("/v1/auth/verify", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    assert client.get("/v1/auth/verify", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    assert client.get("/v1/auth/verify", headers=login(client, "admin@test.local")).status_code == 200


def test_admin_routes_401_without_token_403_for_analyst_200_for_admin(client, caplog):
    caplog.set_level(logging.WARNING, logger="fragrancia.security")

    assert client.get("/v1/admin/users").status_code == 401
    assert client.get("/v1/admin/users", headers=login(client, "analyst@test.local")).status_code == 403
    assert client.get("/v1/admin/users", headers=login(client, "admin@test.local")).status_code == 200
    assert "401 GET /v1/admin/users" in caplog.text
    assert "403 GET /v1/admin/users" in caplog.text


def test_admin_creates_user_who_can_then_login(client):
    admin = login(client, "admin@test.local")
    body = {"email": "New@Test.local", "password": "un-mot-de-passe", "roles": ["logistics"]}

    created = client.post("/v1/admin/users", json=body, headers=admin)
    again = client.post("/v1/admin/users", json=body, headers=admin)
    bad_role = client.post("/v1/admin/users", json={**body, "email": "x@test.local", "roles": ["pirate"]}, headers=admin)
    new_login = client.post("/v1/auth/login", json={"email": "new@test.local", "password": "un-mot-de-passe"})

    assert created.status_code == 201
    assert created.json()["roles"] == ["logistics"]
    assert "password" not in created.json() and "password_hash" not in created.json()
    assert again.status_code == 409
    assert bad_role.status_code == 422
    assert new_login.status_code == 200
