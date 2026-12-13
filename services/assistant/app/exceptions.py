class IndexNotReady(Exception):
    """L'index n'a pas encore été construit (POST /v1/assistant/index)."""


class ServiceUnavailable(Exception):
    """Un service appelé (Catalogue, fournisseur du LLM) ne répond pas ou refuse : args[0] = son nom."""
