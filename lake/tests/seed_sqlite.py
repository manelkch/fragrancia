"""Charge data/seed/postgres_seed.sql dans SQLite (en mémoire) pour les tests du lake, sans PostgreSQL.

Les tables sont créées d'après les colonnes des INSERT du seed (et non d'après init.sql, qui contient des
fonctions, des partitions et des triggers propres à PostgreSQL). Le lake ne teste ici que ses transformations ;
les contraintes du schéma sont testées à part, sur un vrai PostgreSQL (db/tests).
"""
import re
import sqlite3

_INSERT = re.compile(r"^INSERT INTO (\w+)\.(\w+) \(([^)]*)\) VALUES", re.M)


def load(repo):
    c = sqlite3.connect(":memory:")
    for s in ("orders", "payments", "inventory", "auth"):
        c.execute(f"ATTACH ':memory:' AS {s}")
    seed = open(f"{repo}/data/seed/postgres_seed.sql", encoding="utf-8").read()
    for schema, table, cols in sorted(set(_INSERT.findall(seed))):
        c.execute(f"CREATE TABLE IF NOT EXISTS {schema}.{table} ({cols})")
    seed = re.sub(r"^(BEGIN|COMMIT);\s*$", "", seed, flags=re.M)
    seed = re.sub(r"^TRUNCATE[^;]*;", "", seed, flags=re.M)
    seed = re.sub(r"^DO \$\$.*?\$\$;\s*$", "", seed, flags=re.M)
    c.executescript(seed)
    return c
