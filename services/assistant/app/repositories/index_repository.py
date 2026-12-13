"""L'index sur disque : vectors.npy (une ligne par fiche) + products.json (les fiches, dans le même ordre).

2 000 fiches x 1 024 dimensions = 8 Mo : tout tient en mémoire. Pas de base vectorielle (justifié dans ADR-010).
"""
import json
from pathlib import Path

import numpy as np


def save(directory: Path, vectors: np.ndarray, products: list[dict], meta: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    np.save(directory / "vectors.npy", vectors)
    (directory / "products.json").write_text(json.dumps(products, ensure_ascii=False))
    (directory / "meta.json").write_text(json.dumps(meta))


def load(directory: Path) -> tuple[np.ndarray, list[dict], dict] | None:
    if not (directory / "vectors.npy").exists():
        return None
    vectors = np.load(directory / "vectors.npy")
    products = json.loads((directory / "products.json").read_text())
    meta = json.loads((directory / "meta.json").read_text())
    return vectors, products, meta
