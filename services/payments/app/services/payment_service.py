from app.db import get_connection
from app.exceptions import PaymentNotFound, PaymentNotRefundable
from app.repositories import payment_repository as repo

MAX_AMOUNT_CENTS = 50_000  # 500 euros : au-delà, le "prestataire de paiement" simulé refuse


def decide_status(amount_cents: int) -> str:
    if amount_cents > MAX_AMOUNT_CENTS:
        return "REFUSED"
    return "AUTHORIZED"


def create_payment(order_id: int, amount_cents: int) -> tuple[dict, bool]:
    """Renvoie (paiement, created). created=False si un paiement existait déjà."""
    with get_connection() as conn:
        with conn.transaction():
            repo.lock_order(conn, order_id)
            existing = repo.find_by_order_id(conn, order_id)
            if existing is not None:
                return existing, False
            status = decide_status(amount_cents)
            return repo.insert(conn, order_id, amount_cents, status), True


def get_payment(order_id: int) -> dict:
    with get_connection() as conn:
        payment = repo.find_by_order_id(conn, order_id)
    if payment is None:
        raise PaymentNotFound(order_id)
    return payment


def refund_payment(order_id: int) -> dict:
    with get_connection() as conn:
        with conn.transaction():
            repo.lock_order(conn, order_id)
            payment = repo.find_by_order_id(conn, order_id)
            if payment is None:
                raise PaymentNotFound(order_id)
            if payment['status'] != 'AUTHORIZED':
                raise PaymentNotRefundable(order_id)
            return repo.update_status(conn, order_id, 'REFUNDED')