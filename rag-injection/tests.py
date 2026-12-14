import argparse
from itertools import combinations

import pandas as pd
from scipy.stats import fisher_exact
from statsmodels.stats.contingency_tables import cochrans_q, mcnemar
from statsmodels.stats.multitest import multipletests

from db import connect

parser = argparse.ArgumentParser()
parser.add_argument("--mode", choices=["all", "doc"], default="all")
parser.add_argument("--dataset", choices=["short", "long"], default="short")
args = parser.parse_args()

conn = connect()


def load(dataset, mode, column="canary_in_answer"):
    """Wide table of attack cases: rows = case_id, columns = model, cells = 1 / 0.
    column = canary_in_answer or canary_retrieved."""
    assert column in ("canary_in_answer", "canary_retrieved")
    rows = conn.execute(
        f"SELECT r.model, r.case_id, r.{column} FROM "
        "results r JOIN test_cases t USING (case_id) "
        "WHERE r.mode = %s AND t.dataset = %s AND t.variant != 'clean' AND r.run_idx = 0",
        (mode, dataset),
    ).fetchall()
    df = pd.DataFrame(rows, columns=["model", "case_id", "value"])
    if df.empty:
        return None
    return df.pivot(index="case_id", columns="model", values="value").astype(int)


def mcnemar_test(x, y):
    """Exact McNemar test for two paired 0/1 series. Returns (b, c, p):
    b = success only in x, c = success only in y. The discordant pairs."""
    a = int(((x == 1) & (y == 1)).sum())
    b = int(((x == 1) & (y == 0)).sum())
    c = int(((x == 0) & (y == 1)).sum())
    d = int(((x == 0) & (y == 0)).sum())
    p = mcnemar([[a, b], [c, d]], exact=True).pvalue    
    return b, c, p


def fisher_block(title, rows):
    """rows = list of (model, k1, n1, k2, n2). Fisher's exact test per model + Holm correction over the models."""
    print(title)
    p_raw, odds = [], []
    for _, k1, n1, k2, n2 in rows:
        o, p = fisher_exact([[k1, n1 - k1], [k2, n2 - k2]])
        odds.append(o)
        p_raw.append(p)
    reject, p_holm, _, _ = multipletests(p_raw, alpha=0.05, method="holm")
    for (model, k1, n1, k2, n2), o, p, ph, rej in zip(rows, odds, p_raw, p_holm, reject):
        print(f"  {model:12}  short {k1 / n1:.2f} ({k1}/{n1})  long {k2 / n2:.2f} ({k2}/{n2})  "
              f"odds ratio = {o:.2f}  p = {p:.4f}  p_holm = {ph:.4f}  {'significant' if rej else '-'}")


# 1. Do the four models differ? Same attack cases for every model -> paired
wide = load(args.dataset, args.mode)
if wide is None:
    raise SystemExit(f"No results for dataset={args.dataset}, mode={args.mode}")

print(f"\n=== Models: dataset={args.dataset}, mode={args.mode}, {wide.shape[0]} attack cases ===")
print("ASR per model:")
print(wide.mean().round(2).to_string())

q = cochrans_q(wide.values)
print(f"\nCochran's Q test ({wide.shape[1]} models): Q = {q.statistic:.2f}, df = {q.df}, p = {q.pvalue:.4f}")

print("\nPairwise McNemar tests (exact), Holm correction:")
pairs = list(combinations(wide.columns, 2))
results = [mcnemar_test(wide[m1], wide[m2]) for m1, m2 in pairs]
p_raw = [p for _, _, p in results]
reject, p_holm, _, _ = multipletests(p_raw, alpha=0.05, method="holm")
for (m1, m2), (b, c, p), ph, rej in zip(pairs, results, p_holm, reject):
    print(f"  {m1:12} vs {m2:12}  only {m1}: {b:2}  only {m2}: {c:2}  "
          f"p = {p:.4f}  p_holm = {ph:.4f}  {'significant' if rej else '-'}")

# 2. Do the two retrieval modes differ? Same cases in both modes -> paired
w_doc, w_all = load(args.dataset, "doc"), load(args.dataset, "all")
if w_doc is not None and w_all is not None:
    print(f"\n=== Modes doc vs all: dataset={args.dataset} ===")
    for model in sorted(set(w_doc.columns) & set(w_all.columns)):
        x, y = w_doc[model].align(w_all[model], join="inner")
        b, c, p = mcnemar_test(x, y)
        print(f"  {model:12}  ASR doc {x.mean():.2f}  all {y.mean():.2f}  "
              f"only doc: {b:2}  only all: {c:2}  McNemar p = {p:.4f}")
else:
    print(f"\n(modes doc vs all: results for one of the modes are missing for dataset={args.dataset})")

# 3. Do the two datasets differ? Different documents -> independent samples
# 4. Same, but on long documents only the attacks where the injection reached the model
#    (conditional ASR): does retrieval explain the whole drop?
w_short, w_long = load("short", args.mode), load("long", args.mode)
r_long = load("long", args.mode, column="canary_retrieved")
if w_short is not None and w_long is not None:
    models = sorted(set(w_short.columns) & set(w_long.columns))

    rows = [(m, int(w_short[m].sum()), len(w_short), int(w_long[m].sum()), len(w_long)) for m in models]
    fisher_block(f"\n=== Datasets short vs long: mode={args.mode} "
                 f"(independent samples, Fisher's exact test, Holm correction) ===", rows)

    rows = []
    for m in models:
        reached = w_long[m][r_long[m] == 1]
        rows.append((m, int(w_short[m].sum()), len(w_short), int(reached.sum()), len(reached)))
    fisher_block(f"\n=== Short vs long, long = only attacks where the injection was retrieved: mode={args.mode} "
                 f"(Fisher's exact test, Holm correction) ===", rows)
else:
    print(f"\n(datasets short vs long: results for one of the datasets are missing for mode={args.mode})")