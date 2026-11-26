class PaymentNotFound(Exception):
    """Aucun paiement pour cette commande."""


class PaymentNotRefundable(Exception):
    """Le paiement existe mais n'est pas AUTHORIZED."""