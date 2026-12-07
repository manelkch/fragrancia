"""Charge data/seed/postgres_seed.sql dans SQLite (en mémoire) pour les tests locaux, sans PostgreSQL."""
import re, sqlite3

def load(repo):
    c = sqlite3.connect(":memory:")
    for s in ("orders", "payments", "inventory", "auth"):
        c.execute(f"ATTACH ':memory:' AS {s}")
    ddl = open(f"{repo}/db/postgreSQL/init.sql").read()
    ddl = re.sub(r"CREATE SCHEMA[^;]*;", "", ddl)
    ddl = re.sub(r"REFERENCES \w+\.\w+\(\w+\)", "", ddl)
    ddl = re.sub(r"\bSERIAL PRIMARY KEY", "INTEGER PRIMARY KEY", ddl)
    c.executescript(ddl)
    seed = open(f"{repo}/data/seed/postgres_seed.sql").read()
    seed = re.sub(r"^(BEGIN|COMMIT);\s*$", "", seed, flags=re.M)
    seed = re.sub(r"^TRUNCATE[^;]*;", "", seed, flags=re.M)
    seed = re.sub(r"^DO \$\$.*?\$\$;\s*$", "", seed, flags=re.M)
    c.executescript(seed)
    return c
