import os
import sys
from pathlib import Path

# Tests locaux : Parquet à la place de Delta (pas de jars Maven en local), dossier temporaire à la place de MinIO.
os.environ["LAKE_FORMAT"] = "parquet"
os.environ["SPARK_SHUFFLE_PARTITIONS"] = "2"
os.environ["PII_SALT"] = "sel-de-test-uniquement-0123456789"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from fragrancia_lake.spark import get_spark


@pytest.fixture(scope="session")
def spark():
    os.environ["LAKE_ROOT"] = "/tmp/fragrancia-lake-tests-unused"
    s = get_spark("tests")
    yield s
    s.stop()


@pytest.fixture()
def lake(tmp_path, monkeypatch):
    monkeypatch.setenv("LAKE_ROOT", str(tmp_path))
    return tmp_path
