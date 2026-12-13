class ProductNotFound(Exception):
    pass


class ProductAlreadyExists(Exception):
    pass


class InvalidProduct(Exception):
    """Données refusées par les règles métier ou par le validateur $jsonSchema de MongoDB."""


class ProductOrdered(Exception):
    """Le produit apparaît dans au moins une commande : on ne le supprime pas, on l'archive."""


class ServiceUnavailable(Exception):
    """Un service appelé (Auth, Commandes, Stock) ne répond pas ou répond une erreur inattendue."""
