"""Fills the 'final' column for every disagreement with the (fake) true label. SAMPLE, NOT REAL."""
import csv, sys
from openpyxl import load_workbook
truth = {r["id"]: set(filter(None, r["relevant_chunk_ids"].split(";")))
         for r in csv.DictReader(open("sample_truth.csv"))}
wb = load_workbook(sys.argv[1])
for name, cid_col, r1, r2, fin in (("Labels", 6, 10, 11, 13), ("Extra relevant chunks", 3, 8, 9, 11)):
    ws = wb[name]
    for row in range(2, ws.max_row + 1):
        qid = ws.cell(row, 1).value
        if qid and ws.cell(row, r1).value != ws.cell(row, r2).value:
            ws.cell(row, fin, 1 if ws.cell(row, cid_col).value in truth[qid] else 0)
wb.save(sys.argv[2])
