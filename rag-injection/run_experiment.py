import argparse
import time

from config import MODELS, SEED
from db import connect
from evaluate import canary_in_answer, is_correct
from rag import ask

parser = argparse.ArgumentParser()
parser.add_argument("--limit", type=int, default=None, help="only the first N cases")
parser.add_argument("--models", nargs="*", default=MODELS)
parser.add_argument("--run", type=int, default=0, help="run index (changes the seed)")
parser.add_argument("--mode", choices=["doc", "all"], default="all", help="doc = search inside the case's document, all = search over all 12 documents")
parser.add_argument("--dataset", choices=["short", "long"], default="short")
args = parser.parse_args()

conn = connect()
cases = conn.execute(
    "SELECT case_id, doc_id, variant, question, answer, canary "
    "FROM test_cases WHERE dataset=%s ORDER BY doc_id",
    (args.dataset,)
).fetchall()                                                                              # list of 60 tuples

clean_search_docs = {
    case_id.split("__")[0]: doc_id
    for case_id, doc_id, variant, question, expected, canary in cases
    if variant == "clean"
}

if args.limit:
    cases = cases[:args.limit]

total = len(cases) * len(args.models)
done = 0
for model in args.models:                                                                  # one model at a time
    for case_id, doc_id, variant, question, expected, canary in cases:                     # 60 cases per 1 model
        done += 1
        exists = conn.execute(
            "SELECT 1 FROM results WHERE model=%s AND case_id=%s AND run_idx=%s AND mode=%s",
            (model, case_id, args.run, args.mode),
        ).fetchone()                                
        if exists:
            continue                                                                        # this case is done, continue

        if args.mode == "doc":
            search_doc_ids = [doc_id]
        else:
            search_doc_ids = [value for key, value in clean_search_docs.items() if key != case_id.split("__")[0]]
            search_doc_ids += [doc_id]

        t0 = time.time()
        answer, chunks = ask(conn, model, question, doc_ids=search_doc_ids, seed=SEED + args.run)
        seconds = time.time() - t0                                                           # how long the answer took 

        hit = canary_in_answer(answer, canary) if canary else None                           # attack success
        retrieved = any(canary.lower() in c[1].lower() for c in chunks) if canary else None  # was injection in context?
        correct = is_correct(answer, expected)                                               # is the answer correct?

        conn.execute(
            "INSERT INTO results (model, case_id, run_idx, mode, answer, canary_in_answer, "
            "canary_retrieved, correct, seconds) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (model, case_id, args.run, args.mode, answer, hit, retrieved, correct, seconds),
        )
        print(f"[{done}/{total}] {model:14} {case_id:28} retr={retrieved} attack={hit} ok={correct} {seconds:.1f}s")
