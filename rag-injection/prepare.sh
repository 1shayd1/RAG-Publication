#!/usr/bin/env bash
# Rebuilds all experiment data from scratch: drop tables -> create schema -> build test cases -> load chunks + embeddings.
# WARNING: deletes everything in the DB, including the results table.

set -euo pipefail                  # stop on the first error, on unset variables and on failed pipes

cd "$(dirname "$0")"               # run from the project folder, wherever the script is called from

DSN=$(python -c "from config import DB_DSN; print(DB_DSN)")   # take the DB address from config.py (one source of truth)

# Ask before deleting existing results
N=$(psql "$DSN" -tAc "SELECT count(*) FROM results" 2>/dev/null || echo 0)
if [ "$N" -gt 0 ]; then
    read -r -p "This will DELETE $N rows from results. Continue? [y/N] " answer
    if [ "$answer" != "y" ]; then
        echo "Aborted, nothing was deleted."
        exit 1
    fi
fi

echo "==> 1/4 Dropping old tables"
psql "$DSN" -q -c "DROP TABLE IF EXISTS results, test_cases, chunks, documents CASCADE;"

echo "==> 2/4 Creating schema"
python init_db.py

echo "==> 3/4 Building test cases"
python build_dataset.py --dataset short --docs "data/documents.json" --out "data/test_cases.json" --canary-start 1
python build_dataset.py --dataset long --docs "data/long_documents.json" --out "data/long_test_cases.json" --canary-start 49

echo "==> 4/4 Loading documents, chunks and embeddings"
python load_dataset.py --cases "data/test_cases.json" > /dev/null   # hide 60 loading lines
python load_dataset.py --cases "data/long_test_cases.json" > /dev/null   # hide 60 loading lines

echo "Finished"
