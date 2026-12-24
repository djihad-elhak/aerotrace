"""Find near-identical rules across the whole of Title 14 (226 parts), with Spark.

Why: the same requirement is often copied for each aircraft type. When one copy is amended, the
others may have to follow. This job lists the copies.

How: each section becomes a set of 5-word sequences. Similarity is the Jaccard index,
|A and B| / |A or B|. Comparing every pair grows with the square of the number of sections, so
MinHash puts likely matches in the same bucket and only those pairs are compared.

  python ops/spark/similar_sections.py DIR/parts out.csv            Spark on all local cores
  spark-submit --master spark://... ops/spark/similar_sections.py ...   on a cluster
  python ops/spark/similar_sections.py DIR/parts out.csv --exact    one process, every pair
"""

import argparse
import csv
import os
import re
import sys
import time

WORDS, HASHES, THRESHOLD, FEATURES = 5, 8, 0.8, 1 << 20
WORD = re.compile(r"[a-z]+|\d+(?:\.\d+)?")


def section(raw: str):
    """(id, title, text) of one file, or None if it is not a section."""
    head = re.search(r"^## § (\d+\.\S+)\s*(.*)$", raw, re.M)
    if not head or "[Reserved]" in head[2]:
        return None
    body = [
        ln for ln in raw[head.end() :].splitlines() if ln.strip() and not ln.startswith(("[", "§"))
    ]
    return head[1], head[2].strip().rstrip("."), " ".join(body)


def shingles(text: str) -> list[str]:
    """5-word sequences. References to other sections are left out: they differ between copies."""
    w = WORD.findall(re.sub(r"§+\s*[\d.]+(\([a-z0-9]+\))*", " ", text.lower()))
    return sorted({" ".join(w[i : i + WORDS]) for i in range(len(w) - WORDS + 1)})


def with_spark(folder: str, master: str | None):
    from pyspark.ml.feature import HashingTF, MinHashLSH
    from pyspark.sql import SparkSession
    from pyspark.sql import functions as F

    b = SparkSession.builder.appName("similar-sections").config(
        "spark.sql.shuffle.partitions", "16"
    )
    spark = (b.master(master) if master else b).getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    files = spark.sparkContext.wholeTextFiles(f"{folder}/*/*.txt", minPartitions=16)
    rows = (files.map(lambda f: section(f[1])).filter(bool)
            .map(lambda s: (*s[:2], shingles(s[2]))).filter(lambda s: len(s[2]) >= 20))  # fmt: skip
    df = rows.toDF(["id", "title", "shingles"])
    df = (
        HashingTF(inputCol="shingles", outputCol="v", numFeatures=FEATURES, binary=True)
        .transform(df)
        .cache()
    )
    n = df.count()
    model = MinHashLSH(inputCol="v", outputCol="h", numHashTables=HASHES, seed=1).fit(df)
    pairs = model.approxSimilarityJoin(df, df, 1 - THRESHOLD, "distance").where(
        "datasetA.id < datasetB.id"
    )
    out = pairs.select("datasetA.id", "datasetB.id", "datasetA.title",
                       F.round(1 - F.col("distance"), 3)).collect()  # fmt: skip
    spark.stop()
    return n, [tuple(r) for r in out]


def exact(folder: str):
    from pathlib import Path

    import numpy as np
    from scipy import sparse

    items = [s for f in Path(folder).glob("*/*.txt") if (s := section(f.read_text("utf-8")))]
    items = [(i, t, sh) for i, t, x in items if len(sh := shingles(x)) >= 20]
    vocab: dict[str, int] = {}
    ij = [(r, vocab.setdefault(s, len(vocab))) for r, (_, _, sh) in enumerate(items) for s in sh]
    r, c = np.array(ij).T
    m = sparse.csr_matrix((np.ones(len(r), np.int32), (r, c)), shape=(len(items), len(vocab)))
    size, both = np.asarray(m.sum(1)).ravel(), sparse.triu(m @ m.T, 1).tocoo()
    jaccard = both.data / (size[both.row] + size[both.col] - both.data)
    out = []
    for a, b, j in zip(both.row, both.col, jaccard, strict=True):
        if j >= THRESHOLD:
            (x, tx), (y, ty) = sorted([items[a][:2], items[b][:2]])
            out.append((x, y, tx, round(float(j), 3)))
    return len(items), out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("folder")
    p.add_argument("out")
    p.add_argument("--exact", action="store_true")
    p.add_argument("--master", help="for example local[2]; spark-submit sets it by itself")
    a = p.parse_args()
    start = time.perf_counter()
    default = None if "SPARK_ENV_LOADED" in os.environ else "local[*]"
    n, pairs = exact(a.folder) if a.exact else with_spark(a.folder, a.master or default)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["section_a", "section_b", "title", "similarity"])
        w.writerows(sorted(pairs))
    print(
        f"{n} sections, {len(pairs)} similar pairs, {time.perf_counter() - start:.1f} s",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
