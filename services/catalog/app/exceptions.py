class ProductNotFound(Exception):
    pass


class ProductAlreadyExists(Exception):
    pass


class InvalidProduct(Exception):
    """Données refusées par les règles métier ou par le validateur $jsonSchema de MongoDB."""
