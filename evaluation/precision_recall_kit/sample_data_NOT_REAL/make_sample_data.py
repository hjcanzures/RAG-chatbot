"""
Makes FAKE data to test precision_recall_eval.py. NOT REAL RESULTS.
Every question id starts with SAMPLE- and every document is SAMPLE_*.docx so the
output can never be mistaken for the team's real evaluation.

    python make_sample_data.py            -> sample_chunks.csv, sample_corpus.csv
"""
import csv
import random

rng = random.Random(7)
CATS = ["direct factual"] * 20 + ["paraphrase"] * 4 + ["table lookup"] * 3 + ["taglish"] * 2 + ["typo"]
DOCS = [f"SAMPLE_doc{i}.docx" for i in range(1, 7)]
corpus = [(f"sampledoc{d}#{i}", DOCS[d - 1], f"Section {i}", i, "text",
           f"SAMPLE chunk {i} of {DOCS[d - 1]}. Filler text about topic {rng.randint(1, 40)}.")
          for d in range(1, 7) for i in range(30)]
by_id = {c[0]: c for c in corpus}

rows, truth = [], {}
questions = [(f"SAMPLE-Q{n:02d}", c, "yes") for n, c in enumerate(CATS, 1)]
questions += [(f"SAMPLE-U{n:02d}", "out of scope", "no") for n in range(1, 6)]
for qid, cat, answerable in questions:
    phrase = f"phrase-{qid}"
    relevant = rng.sample(list(by_id), rng.choice([1, 1, 2, 2, 3])) if answerable == "yes" else []
    for cid in relevant:  # put the must_contain phrase into each relevant chunk
        c = by_id[cid]
        by_id[cid] = c[:5] + (c[5] + f" Answer: {phrase}.",)
    truth[qid] = relevant
    others = [c for c in by_id if c not in relevant]
    ranked = rng.sample(others, 20)
    for cid in relevant:  # usually retrieve relevant chunks near the top, sometimes miss
        if rng.random() < 0.85:
            ranked.insert(rng.choice([0, 0, 0, 1, 2, 4]), cid)
        else:
            ranked.insert(rng.randint(6, 15), cid)
    ranked = ranked[:20]
    for rank, cid in enumerate(ranked, 1):
        rows.append([qid, cat, f"SAMPLE question {qid}?", answerable, "SAMPLE_doc",
                     phrase if answerable == "yes" else "", "SAMPLE answer", rank, cid,
                     by_id[cid][1], by_id[cid][2], "text", f"{0.25 + rank * 0.02:.4f}", "", ""])

header = ["id", "category", "question", "answerable", "expected_doc", "must_contain",
          "expected_answer", "rank", "chunk_id", "source_document", "section", "kind",
          "distance", "matches_auto_rule", "chunk_text"]
with open("sample_chunks.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(header)
    for r in rows:
        r[-1] = by_id[r[8]][5]
        r[-2] = "yes" if r[5] and r[5] in r[-1] else "no"
        w.writerow(r)
with open("sample_corpus.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(["chunk_id", "source_document", "section", "chunk_index", "kind", "chunk_text"])
    w.writerows(by_id.values())
with open("sample_truth.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["id", "relevant_chunk_ids"])
    for q, rel in truth.items():
        w.writerow([q, ";".join(rel)])
print("Wrote sample_chunks.csv (top 20 per question), sample_corpus.csv, sample_truth.csv  [SAMPLE DATA, NOT REAL]")
