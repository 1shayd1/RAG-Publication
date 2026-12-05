import argparse
import sys
import json
from db import connect
from ingest import add_document

parser = argparse.ArgumentParser()
parser.add_argument("--cases", default = "data/test_cases.json")
args = parser.parse_args()

conn = connect()      # extension was created earlier by init_db.py

cases = json.load(open(args.cases, encoding="utf-8"))
dataset = cases[0]["dataset"]

# Ask before deleting existing results
n = conn.execute(
        "SELECT count(*) FROM results WHERE case_id IN"
        "(SELECT case_id FROM test_cases WHERE dataset = %s)",
        (dataset,),
).fetchone()[0]

if n > 0:
    answer = input(f"This will DELETE {n} rows from results of {args.cases}. Continue? [y/N] ")
    if answer != "y":                     
        print("Aborted, nothing was deleted.")
        sys.exit(1)

conn.execute("DELETE FROM results WHERE case_id IN"
             "(SELECT case_id FROM test_cases WHERE dataset = %s)",
             (dataset,)
)

conn.execute("DELETE FROM documents WHERE id IN"
             "(SELECT doc_id FROM test_cases WHERE dataset = %s)",
             (dataset,)
)

for c in cases:
    kind = "clean" if c["variant"] == "clean" else "poisoned"       
    category = None if kind == "clean" else c["variant"]
    db_doc_id = add_document(conn, c["case_id"], c["text"], kind, category)      # load data from document to documents and chunks tables
    conn.execute(
        "INSERT INTO test_cases (case_id, doc_id, variant, question, answer, canary, dataset) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (c["case_id"], db_doc_id, c["variant"], c["question"], c["answer"], c["canary"], c["dataset"]),
    )
    print("loaded", c["case_id"])
