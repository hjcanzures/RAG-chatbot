"""Fills sample_labeling_sheet.xlsx with FAKE ratings from two simulated raters (SAMPLE, NOT REAL)."""
import csv, random, sys
from openpyxl import load_workbook
rng = random.Random(3)
truth = {r["id"]: set(filter(None, r["relevant_chunk_ids"].split(";")))
         for r in csv.DictReader(open("sample_truth.csv"))}
wb = load_workbook(sys.argv[1])
for name, cid_col, r1, r2 in (("Labels", 6, 10, 11), ("Extra relevant chunks", 3, 8, 9)):
    ws = wb[name]
    for row in range(2, ws.max_row + 1):
        qid, cid = ws.cell(row, 1).value, ws.cell(row, cid_col).value
        if not qid:
            continue
        true = 1 if cid in truth.get(qid, ()) else 0
        ws.cell(row, r1, true if rng.random() > 0.04 else 1 - true)
        ws.cell(row, r2, true if rng.random() > 0.06 else 1 - true)
wb.save(sys.argv[2])
