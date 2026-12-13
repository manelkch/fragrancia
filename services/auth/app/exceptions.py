class InvalidCredentials(Exception):
    """Email inconnu, mauvais mot de passe ou compte désactivé : volontairement indistinguables."""


class UserNotFound(Exception):
    pass


class EmailAlreadyUsed(Exception):
    pass


class UnknownRole(Exception):
    pass
