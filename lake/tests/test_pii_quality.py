from fragrancia_lake import quality
from fragrancia_lake.pii import pseudonymize
from pyspark.sql import functions as F


def test_pseudonymize_est_stable_et_cache_l_email(spark):
    df = spark.createDataFrame([("Lucie@Example.com ",), ("lucie@example.com",), ("autre@example.com",), (None,)], "email string")
    out = [r[0] for r in df.select(pseudonymize(F.col("email"), "sel-de-test-uniquement-0123456789")).collect()]
    assert out[0] == out[1]                     # casse et espaces ignorés
    assert out[0] != out[2]
    assert out[0].startswith("cus_") and "example" not in out[0] and "@" not in out[0]
    assert out[3] is None                       # email absent -> rejeté plus tard par la qualité


def test_sel_different_donne_code_different(spark):
    df = spark.createDataFrame([("a@b.fr",)], "email string")
    a = df.select(pseudonymize(F.col("email"), "sel-numero-un-0123456789")).first()[0]
    b = df.select(pseudonymize(F.col("email"), "sel-numero-deux-012345678")).first()[0]
    assert a != b


def test_qualite_rejette_vide_doublon_et_valeur_anormale(spark):
    df = spark.createDataFrame(
        [(1, "PAID", 100), (1, "PAID", 100), (2, "???", 50), (3, "PAID", -5), (None, "PAID", 10), (4, "PAID", 20)],
        "id int, status string, total int")
    rules = [quality.not_null("id"), quality.unique("id"), quality.one_of("status", ("PAID", "SHIPPED")),
             quality.between("total", 0, 1000)]
    good, rejects, report = quality.check(df, rules, "test.orders", "run1")
    assert sorted(r["id"] for r in good.collect()) == [1, 4]
    assert rejects.count() == 4
    assert report["total_rows"] == 6 and report["rejected_rows"] == 4
    assert report["pass_rate"] == 33.33
    assert '"unique:id": 1' in report["rules"] and '"not_null:id": 1' in report["rules"]
    assert "_dq_errors" in rejects.columns and "_dq_dataset" in rejects.columns
