"""Lance tout le pipeline batch : raw -> staging -> curated -> consumption, puis régénère les docs.

Usage : python -m fragrancia_lake.jobs.run_batch [--skip-raw] [--sources postgres mongo files]
Rejouable à volonté : raw remplace le jour courant, les autres zones sont réécrites (nouvelle version Delta).
"""
from __future__ import annotations

import argparse
import time
import uuid

from fragrancia_lake.jobs import consumption, curated, raw_ingest, render_docs, staging
from fragrancia_lake.spark import get_spark


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-raw", action="store_true", help="ne pas ré-ingérer les sources")
    ap.add_argument("--sources", nargs="+", default=["postgres", "mongo", "files"])
    args = ap.parse_args()

    run_id = uuid.uuid4().hex[:12]
    spark = get_spark("fragrancia-lake-batch")
    print(f"Run {run_id}")
    steps = []
    if not args.skip_raw:
        steps.append(("raw", lambda: raw_ingest.run(spark, run_id, tuple(args.sources))))
    steps += [
        ("staging", lambda: staging.run(spark, run_id)),
        ("curated", lambda: curated.run(spark, run_id)),
        ("consumption", lambda: consumption.run(spark, run_id)),
        ("docs", lambda: render_docs.run(spark)),
    ]
    for name, fn in steps:
        t0 = time.time()
        print(f"→ {name}")
        fn()
        print(f"  ({time.time() - t0:.1f} s)")
    spark.stop()


if __name__ == "__main__":
    main()
