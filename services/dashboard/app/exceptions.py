class LakeUnavailable(Exception):
    """Le Data Lake ne répond pas, ou la table n'a pas encore été calculée (-> 503)."""
