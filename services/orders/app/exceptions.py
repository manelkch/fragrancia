class CustomerNotFound(Exception):
    pass


class OrderNotFound(Exception):
    pass


class ProductUnavailable(Exception):
    """Produit inconnu ou inactif dans le catalogue."""


class ServiceUnavailable(Exception):
    """Un service appelé ne répond pas ou répond une erreur inattendue."""


class CustomerAccountNotLinked(Exception):
    """Compte client (rôle customer) sans client correspondant dans orders.customers."""
