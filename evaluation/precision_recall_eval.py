"""
Precision@k / Recall@k evaluation for the AskNEU retrieval test.

retrieval_test.py only records the FIRST chunk that matches the automatic
expected_doc / must_contain rule, so it can give Hit@k and MRR but not
Precision@k or Recall@k. Those two need a human judgement for EVERY retrieved
chunk ("does this chunk help answer the question?") plus a list of ALL relevant
chunks in the corpus for each question. This script handles the whole workflow:

  1. make-sheet   chunks_<label>.csv  ->  labeling_sheet.xlsx
                  (one row per question x retrieved chunk, columns for two raters)
  2. (two people fill in the sheet independently, 1 = relevant, 0 = not relevant)
  3. kappa        labeling_sheet.xlsx ->  Cohen's kappa + list of disagreements
  4. (the raters meet, settle every disagreement, and fill the "final" column)
  5. export       labeling_sheet.xlsx ->  labels.csv   (id, chunk_id, relevant)
  6. evaluate     chunks_<label>.csv + labels.csv -> per-question, summary and
                  by-category tables with 95% bootstrap confidence intervals

Examples (run inside the evaluation folder):
    python precision_recall_eval.py make-sheet chunks_scraped90.csv --corpus corpus_chunks.csv --out labeling_sheet.xlsx
    python precision_recall_eval.py kappa labeling_sheet.xlsx
    python precision_recall_eval.py export labeling_sheet.xlsx --out labels.csv
    python precision_recall_eval.py evaluate chunks_scraped90.csv labels.csv --outdir pr_results

Needs: pip install pandas numpy openpyxl
"""
import argparse
import math
import os
import sys

import numpy as np
import pandas as pd

KS = (1, 3, 5)          # cut-offs reported in the paper
TOP = max(KS)           # ranks 1..5 are "the retrieved list"; deeper ranks are only candidates
BOOTSTRAP_ROUNDS = 10000
SEED = 42               # fixed so the confidence intervals are reproducible

LABEL_SHEET = "Labels"
EXTRA_SHEET = "Extra relevant chunks"


# ---------------------------------------------------------------- helpers

def fail(message):
    sys.exit(f"ERROR: {message}")


def norm(text):
    return " ".join(str(text or "").split()).lower()


def is_yes(value):
    return norm(value) in ("yes", "y", "true", "1", "1.0")


def read_csv(path):
    if not os.path.exists(path):
        fail(f"file not found: {path}")
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def read_retrieved(path):
    """Load chunks_<label>.csv (one row per question and retrieved chunk)."""
    df = read_csv(path)
    needed = {"id", "rank", "chunk_id"}
    missing = needed - set(df.columns)
    if missing:
        fail(f"{path} is missing column(s) {sorted(missing)}. "
             "Use the chunks_<label>.csv written by the updated retrieval_test.py.")
    for column, default in (("category", "uncategorised"), ("answerable", "yes"),
                            ("question", ""), ("must_contain", ""), ("expected_answer", ""),
                            ("source_document", ""), ("section", ""), ("chunk_text", "")):
        if column not in df.columns:
            df[column] = default
    if df.empty:
        fail(f"{path} has a header but no rows.")
    df["rank"] = pd.to_numeric(df["rank"], errors="coerce")
    if df["rank"].isna().any():
        fail(f"{path}: some rows have a blank or non-numeric rank.")
    df["rank"] = df["rank"].astype(int)
    df["category"] = df["category"].replace("", "uncategorised")
    dupes = df[df.duplicated(["id", "rank"], keep=False)]
    if len(dupes):
        fail(f"{path}: the same rank appears twice for question(s) "
             f"{sorted(dupes['id'].unique())[:10]}")
    return df


def bootstrap_ci(values, rounds=BOOTSTRAP_ROUNDS, seed=SEED):
    """95% percentile bootstrap CI for the mean, resampling QUESTIONS with replacement."""
    values = np.asarray(values, dtype=float)
    if len(values) < 2:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(values), size=(rounds, len(values)))
    means = values[picks].mean(axis=1)
    return (float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5)))


def cohen_kappa(a, b):
    """Cohen's kappa for two raters' 0/1 labels. Returns (kappa, observed, expected, table)."""
    a = np.asarray(a, dtype=int)
    b = np.asarray(b, dtype=int)
    n = len(a)
    both1 = int(((a == 1) & (b == 1)).sum())
    only_a = int(((a == 1) & (b == 0)).sum())
    only_b = int(((a == 0) & (b == 1)).sum())
    both0 = int(((a == 0) & (b == 0)).sum())
    observed = (both1 + both0) / n
    expected = ((both1 + only_a) * (both1 + only_b) + (only_b + both0) * (only_a + both0)) / n ** 2
    kappa = float("nan") if expected == 1 else (observed - expected) / (1 - expected)
    return kappa, observed, expected, {"both 1": both1, "rater1=1, rater2=0": only_a,
                                       "rater1=0, rater2=1": only_b, "both 0": both0}


def kappa_words(kappa):
    """Landis & Koch (1977) wording, commonly used in theses."""
    if math.isnan(kappa):
        return "undefined (both raters gave the same label to every item)"
    for limit, word in ((0, "poor"), (0.20, "slight"), (0.40, "fair"), (0.60, "moderate"),
                        (0.80, "substantial"), (1.00, "almost perfect")):
        if kappa <= limit:
            return word
    return "almost perfect"


# ---------------------------------------------------------------- 1. make-sheet

def cmd_make_sheet(args):
    from openpyxl import Workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    df = read_retrieved(args.retrieved)
    if not args.include_unanswerable:
        df = df[df["answerable"].map(is_yes).astype(bool)]
    df = df.sort_values(["id", "rank"])
    top = df[df["rank"] <= TOP]
    deeper = df[(df["rank"] > TOP) & (df["rank"] <= args.pool_depth)]

    if top.empty:
        fail(f"{args.retrieved} has no answerable questions with ranks 1-{TOP}.")
    questions = top.drop_duplicates("id")[["id", "category", "question", "must_contain",
                                           "expected_answer"]]

    # Candidate pool for recall: deeper ranks (if retrieval_test ran with --k 20) plus
    # every corpus chunk that contains the must_contain phrase, minus what is already in the top 5.
    candidates = []
    in_top = set(zip(top["id"], top["chunk_id"]))
    for _, r in deeper.iterrows():
        candidates.append((r["id"], r["question"], r["chunk_id"], r["source_document"],
                           r["section"], r["chunk_text"], f"retrieved at rank {r['rank']}"))
    if args.corpus:
        corpus = read_csv(args.corpus)
        corpus["_norm"] = corpus["chunk_text"].map(norm)
        for _, q in questions.iterrows():
            phrase = norm(q["must_contain"])
            if not phrase:
                continue
            for _, c in corpus[corpus["_norm"].str.contains(phrase, regex=False)].iterrows():
                candidates.append((q["id"], q["question"], c["chunk_id"], c["source_document"],
                                   c["section"], c["chunk_text"], "contains must_contain phrase"))
    seen = set(in_top)
    unique_candidates = []
    for cand in candidates:
        if (cand[0], cand[2]) not in seen:
            seen.add((cand[0], cand[2]))
            unique_candidates.append(cand)

    wb = Workbook()
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="DDE7F3")
    rater_fill = PatternFill("solid", fgColor="FFF5CC")
    wrap = Alignment(wrap_text=True, vertical="top")

    # --- README sheet
    ws = wb.active
    ws.title = "README"
    lines = [
        args.title,
        "",
        "WHAT TO DO",
        "1. Each rater works ALONE in their own copy of this file first. Do not look at the other rater's column.",
        "2. On the 'Labels' sheet, read the question, then read the chunk text. Type 1 if the chunk contains information",
        "   that helps answer the question (fully or partly). Type 0 if it does not. Leave nothing blank.",
        "   Judge the chunk text only. Do not use the rank, the document name or the hint to guess.",
        "3. On the 'Extra relevant chunks' sheet, judge the candidate chunks the same way. These were NOT in the",
        "   top 5; they are needed for recall. If you know another relevant chunk, add a row with its chunk_id.",
        "4. Copy both raters' columns into one file. The 'Kappa' sheet then shows agreement automatically,",
        "   and the 'agree?' column marks every DISAGREE row.",
        "5. Meet, discuss each DISAGREE row, and type the agreed value in 'final'. Rows where both raters agree",
        "   can leave 'final' empty: the export step uses the agreed value.",
        "6. Run: python precision_recall_eval.py export <this file> --out labels.csv",
        "",
        "WHAT COUNTS AS RELEVANT (decide this together BEFORE labelling and write it in the paper)",
        "- 1 = the chunk states at least one fact the correct answer needs (the 'answer hint' column shows the key).",
        "- 0 = same topic but missing the needed fact, a different campus/office/program, or only a heading.",
        "- For multi-part questions, a chunk that answers one part counts as 1.",
        "",
        "Chunk IDs are S3 Vectors keys (doc_id#chunk_index). They change if documents are re-ingested or",
        "re-chunked, so labels only apply to the corpus snapshot that produced this sheet.",
    ]
    for i, text in enumerate(lines, start=1):
        ws.cell(row=i, column=1, value=text)
    ws["A1"].font = Font(bold=True, size=14)
    ws.column_dimensions["A"].width = 120

    # --- Labels sheet (top 5)
    ws = wb.create_sheet(LABEL_SHEET)
    headers = ["id", "category", "question", "answer hint (must_contain / expected answer)", "rank",
               "chunk_id", "source_document", "section", "chunk_text",
               "rater1", "rater2", "agree?", "final", "notes"]
    ws.append(headers)
    for _, r in top.iterrows():
        hint = r["must_contain"]
        if r["expected_answer"]:
            hint = f"{hint} | {r['expected_answer']}" if hint else r["expected_answer"]
        ws.append([r["id"], r["category"], r["question"], hint, int(r["rank"]), r["chunk_id"],
                   r["source_document"], r["section"], r["chunk_text"], None, None, None, None, None])
    last = ws.max_row
    for row in range(2, last + 1):
        ws.cell(row=row, column=12, value=(
            f'=IF(AND(ISNUMBER(J{row}),ISNUMBER(K{row})),IF(J{row}=K{row},"yes","DISAGREE"),"")'))
    _style_table(ws, headers, bold, head_fill, wrap,
                 widths=[9, 14, 30, 30, 6, 22, 24, 22, 80, 8, 8, 10, 8, 25], rater_cols="JKM",
                 rater_fill=rater_fill)
    dv = DataValidation(type="whole", operator="between", formula1="0", formula2="1",
                        showErrorMessage=True, error="Type 1 (relevant) or 0 (not relevant).")
    ws.add_data_validation(dv)
    dv.add(f"J2:K{max(last, 2)}")
    dv.add(f"M2:M{max(last, 2)}")
    ws.conditional_formatting.add(f"A2:N{max(last, 2)}", FormulaRule(
        formula=['$L2="DISAGREE"'], fill=PatternFill("solid", fgColor="F8CBAD")))

    # --- Extra relevant chunks sheet (for recall)
    ws = wb.create_sheet(EXTRA_SHEET)
    headers = ["id", "question", "chunk_id", "source_document", "section", "chunk_text",
               "found by", "rater1", "rater2", "agree?", "final", "notes"]
    ws.append(headers)
    for cand in unique_candidates:
        ws.append(list(cand) + [None, None, None, None, None])
    last = max(ws.max_row + 200, 202)  # room for chunks the raters add by hand
    for row in range(2, last + 1):
        ws.cell(row=row, column=10, value=(
            f'=IF(AND(ISNUMBER(H{row}),ISNUMBER(I{row})),IF(H{row}=I{row},"yes","DISAGREE"),"")'))
    _style_table(ws, headers, bold, head_fill, wrap,
                 widths=[9, 30, 22, 24, 22, 80, 22, 8, 8, 10, 8, 25], rater_cols="HIK",
                 rater_fill=rater_fill)
    dv2 = DataValidation(type="whole", operator="between", formula1="0", formula2="1",
                         showErrorMessage=True, error="Type 1 (relevant) or 0 (not relevant).")
    ws.add_data_validation(dv2)
    dv2.add(f"H2:I{last}")
    dv2.add(f"K2:K{last}")

    # --- Kappa sheet (live Excel formulas over the Labels sheet)
    ws = wb.create_sheet("Kappa")
    L = f"'{LABEL_SHEET}'!"
    rows = [
        ("Cohen's kappa for the Labels sheet (top-5 chunks). Fills in as raters type.", None),
        ("", None),
        ("Both raters 1 (a)", f"=COUNTIFS({L}J:J,1,{L}K:K,1)"),
        ("Rater1 = 1, Rater2 = 0 (b)", f"=COUNTIFS({L}J:J,1,{L}K:K,0)"),
        ("Rater1 = 0, Rater2 = 1 (c)", f"=COUNTIFS({L}J:J,0,{L}K:K,1)"),
        ("Both raters 0 (d)", f"=COUNTIFS({L}J:J,0,{L}K:K,0)"),
        ("Items rated by both (n)", "=SUM(B3:B6)"),
        ("Observed agreement po = (a+d)/n", '=IF(B7=0,"",(B3+B6)/B7)'),
        ("Chance agreement pe", '=IF(B7=0,"",((B3+B4)*(B3+B5)+(B5+B6)*(B4+B6))/B7^2)'),
        ("Cohen's kappa = (po-pe)/(1-pe)", '=IF(OR(B7=0,B9=1),"",(B8-B9)/(1-B9))'),
        ("Items still missing a rating",
         f'=COUNTA({L}F:F)-1-B7'),
        ("", None),
        ("Reading kappa (Landis & Koch, 1977): <0 poor, 0-0.20 slight, 0.21-0.40 fair, "
         "0.41-0.60 moderate, 0.61-0.80 substantial, 0.81-1.00 almost perfect.", None),
        ("If almost every chunk gets the same label, kappa can be low even when percent agreement "
         "is high. Report both.", None),
    ]
    for i, (label, formula) in enumerate(rows, start=1):
        ws.cell(row=i, column=1, value=label)
        if formula:
            ws.cell(row=i, column=2, value=formula)
    ws["A1"].font = bold
    ws["A10"].font = bold
    ws["B10"].font = bold
    for cell in ("B8", "B9", "B10"):
        ws[cell].number_format = "0.000"
    ws.column_dimensions["A"].width = 45
    ws.column_dimensions["B"].width = 14

    wb.save(args.out)
    n_q = questions["id"].nunique()
    print(f"Wrote {args.out}: {len(top)} top-{TOP} rows for {n_q} questions, "
          f"{len(unique_candidates)} extra candidate chunks for recall.")
    if not args.corpus and deeper.empty:
        print("Note: no --corpus file and no ranks beyond 5, so the 'Extra relevant chunks' sheet "
              "is empty.\nRecall then only counts relevant chunks found in the top 5 (an optimistic "
              "upper bound). See the README.")


def _style_table(ws, headers, bold, fill, wrap, widths, rater_cols, rater_fill):
    from openpyxl.utils import get_column_letter
    for col, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col)].width = width
        ws.cell(row=1, column=col).font = bold
        ws.cell(row=1, column=col).fill = fill
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for cell in row:
            cell.alignment = wrap
    for letter in rater_cols:
        ws[f"{letter}1"].fill = rater_fill
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"


# ---------------------------------------------------------------- 2. kappa / export

def _read_sheet(path, sheet):
    try:
        df = pd.read_excel(path, sheet_name=sheet, dtype=object)
    except ValueError:
        fail(f"{path} has no sheet named '{sheet}'.")
    df = df[df["id"].notna() & df["chunk_id"].notna()].copy()
    df["id"] = df["id"].astype(str).str.strip()
    df["chunk_id"] = df["chunk_id"].astype(str).str.strip()
    bad = set()
    for column in ("rater1", "rater2", "final"):
        raw = df[column]
        typed = raw.notna() & (raw.astype(str).str.strip() != "")
        df[column] = pd.to_numeric(raw.where(typed), errors="coerce")
        wrong = typed & ~df[column].isin([0, 1])
        bad.update(raw[wrong].astype(str).tolist())
    if bad:
        fail(f"sheet '{sheet}': ratings must be 0 or 1; found {sorted(bad)[:10]}.")
    return df


def cmd_kappa(args):
    report = []
    for sheet in (LABEL_SHEET, EXTRA_SHEET):
        df = _read_sheet(args.sheet, sheet)
        rated = df[df["rater1"].notna() & df["rater2"].notna()]
        missing = len(df) - len(rated)
        if rated.empty:
            print(f"[{sheet}] no rows rated by both raters yet ({missing} rows waiting).")
            continue
        kappa, po, pe, table = cohen_kappa(rated["rater1"], rated["rater2"])
        print(f"\n[{sheet}] items rated by both raters: {len(rated)}"
              + (f"  (WARNING: {missing} rows still missing a rating)" if missing else ""))
        for name, count in table.items():
            print(f"    {name:<22} {count}")
        print(f"    percent agreement     {po:.1%}")
        print(f"    chance agreement      {pe:.3f}")
        print(f"    Cohen's kappa         {kappa:.3f}  ({kappa_words(kappa)})")
        report.append({"sheet": sheet, "items": len(rated), "percent_agreement": round(po, 4),
                       "chance_agreement": round(pe, 4), "cohen_kappa": round(kappa, 4),
                       "interpretation": kappa_words(kappa), **table})
        disagree = rated[rated["rater1"] != rated["rater2"]]
        if len(disagree):
            cols = [c for c in ("id", "rank", "chunk_id", "rater1", "rater2", "final") if c in disagree]
            print(f"    {len(disagree)} disagreement(s) to discuss:")
            print(disagree[cols].to_string(index=False).replace("\n", "\n    "))
    if args.out and report:
        pd.DataFrame(report).to_csv(args.out, index=False)
        print(f"\nSaved kappa table to {args.out}")


def cmd_export(args):
    frames = []
    problems = []
    for sheet in (LABEL_SHEET, EXTRA_SHEET):
        df = _read_sheet(args.sheet, sheet)
        if sheet == EXTRA_SHEET:  # unused hand-entry rows are fine
            df = df[df[["rater1", "rater2", "final"]].notna().any(axis=1)]
        decided = df["final"].copy()
        agreed = df["final"].isna() & (df["rater1"] == df["rater2"]) & df["rater1"].notna()
        decided[agreed] = df.loc[agreed, "rater1"]
        if args.single_rater:
            only1 = decided.isna() & df["rater1"].notna() & df["rater2"].isna()
            decided[only1] = df.loc[only1, "rater1"]
        for idx in df.index[decided.isna()]:
            r = df.loc[idx]
            why = "raters disagree" if r["rater1"] == r["rater1"] and r["rater2"] == r["rater2"] \
                else "missing rating"
            problems.append(f"  [{sheet}] {r['id']} {r['chunk_id']}: {why}, fill the 'final' column")
        frames.append(pd.DataFrame({"id": df["id"], "chunk_id": df["chunk_id"],
                                    "relevant": decided, "source": sheet}))
    if problems:
        print("Cannot export yet. These rows have no agreed label:")
        print("\n".join(problems[:50]))
        if len(problems) > 50:
            print(f"  ... and {len(problems) - 50} more")
        sys.exit(1)
    out = pd.concat(frames).dropna(subset=["relevant"])
    conflicts = out.groupby(["id", "chunk_id"])["relevant"].nunique()
    conflicts = conflicts[conflicts > 1]
    if len(conflicts):
        fail(f"the same chunk got different final labels for one question: {list(conflicts.index)[:5]}")
    out = out.drop_duplicates(["id", "chunk_id"])
    out["relevant"] = out["relevant"].astype(int)
    out.to_csv(args.out, index=False)
    print(f"Wrote {args.out}: {len(out)} labels, {int(out['relevant'].sum())} relevant, "
          f"for {out['id'].nunique()} questions.")


# ---------------------------------------------------------------- 3. evaluate

def per_question_metrics(retrieved, labels, strict):
    labels = labels.copy()
    labels["relevant"] = pd.to_numeric(labels["relevant"], errors="coerce")
    if labels["relevant"].isna().any() or not labels["relevant"].isin([0, 1]).all():
        fail("labels.csv: the relevant column must contain only 0 or 1.")
    relevant_sets = labels[labels["relevant"] == 1].groupby("id")["chunk_id"].apply(set).to_dict()
    judged = set(zip(labels["id"], labels["chunk_id"]))

    rows = []
    unjudged = []
    answerable = retrieved[retrieved["answerable"].map(is_yes)]
    for qid, group in answerable.groupby("id", sort=False):
        group = group[group["rank"] <= TOP].sort_values("rank")
        ranked = list(zip(group["rank"], group["chunk_id"]))
        for _, chunk in ranked:
            if (qid, chunk) not in judged:
                unjudged.append((qid, chunk))
        rel = relevant_sets.get(qid, set())
        flags = [chunk in rel for _, chunk in ranked]
        n_rel = len(rel)
        first = next((rank for rank, chunk in ranked if chunk in rel), None)
        row = {"id": qid, "category": group["category"].iloc[0],
               "question": group["question"].iloc[0], "retrieved": len(ranked),
               "relevant_in_corpus": n_rel,
               "first_relevant_rank": first if first else ""}
        for k in KS:
            hits_k = sum(1 for (rank, _), f in zip(ranked, flags) if f and rank <= k)
            row[f"relevant_in_top{k}"] = hits_k
            row[f"P@{k}"] = hits_k / k
            row[f"R@{k}"] = hits_k / n_rel if n_rel else float("nan")
            row[f"Hit@{k}"] = 1 if hits_k else 0
            row[f"max_P@{k}"] = min(n_rel, k) / k   # best possible precision for this question
        row["MRR@5"] = 1 / first if first else 0.0
        rows.append(row)

    if unjudged:
        message = (f"{len(unjudged)} retrieved chunk(s) have no label, e.g. {unjudged[:3]}. "
                   "They are counted as NOT relevant.")
        if strict:
            fail(message + " (remove --strict to allow this)")
        print("WARNING: " + message)
    extra = set(labels["id"]) - set(answerable["id"])
    if extra:
        print(f"Note: labels.csv has {len(extra)} question id(s) that are not answerable questions "
              f"in the retrieval file; they are ignored: {sorted(extra)[:5]}")
    return pd.DataFrame(rows)


METRICS = [f"P@{k}" for k in KS] + [f"R@{k}" for k in KS] + [f"Hit@{k}" for k in KS] + ["MRR@5"]


def summarise(pq):
    out = []
    for metric in METRICS + [f"max_P@{k}" for k in KS]:
        values = pq[metric].dropna()
        low, high = bootstrap_ci(values)
        out.append({"metric": metric, "mean": values.mean(), "ci95_low": low, "ci95_high": high,
                    "n_questions": len(values)})
    return pd.DataFrame(out)


def by_category(pq):
    rows = []
    for category, group in pq.groupby("category"):
        row = {"category": category, "n_questions": len(group)}
        for metric in METRICS:
            row[metric] = group[metric].dropna().mean()
        row["mean_relevant_in_corpus"] = group["relevant_in_corpus"].mean()
        row["note"] = "n < 5: too few questions to generalise" if len(group) < 5 else ""
        rows.append(row)
    return pd.DataFrame(rows).sort_values(["n_questions", "category"], ascending=[False, True])


def cmd_evaluate(args):
    retrieved = read_retrieved(args.retrieved)
    labels = read_csv(args.labels)
    missing = {"id", "chunk_id", "relevant"} - set(labels.columns)
    if missing:
        fail(f"{args.labels} is missing column(s) {sorted(missing)}.")
    pq = per_question_metrics(retrieved, labels, args.strict)
    if pq.empty:
        fail("no answerable questions found in the retrieval file.")
    summary = summarise(pq)
    cats = by_category(pq)

    os.makedirs(args.outdir, exist_ok=True)
    pq.to_csv(os.path.join(args.outdir, "per_question.csv"), index=False, float_format="%.4f")
    summary.to_csv(os.path.join(args.outdir, "summary.csv"), index=False, float_format="%.4f")
    cats.to_csv(os.path.join(args.outdir, "by_category.csv"), index=False, float_format="%.4f")

    no_rel = pq[pq["relevant_in_corpus"] == 0]
    dist = pq["relevant_in_corpus"].value_counts().sort_index()
    lines = [f"# {args.title}", "",
             f"Answerable questions: {len(pq)}. Retrieved list length: top {TOP}. "
             f"Bootstrap: {BOOTSTRAP_ROUNDS} resamples of questions, seed {SEED}.", "",
             "| Metric | Mean | 95% CI | Questions |", "|---|---|---|---|"]
    for _, r in summary.iterrows():
        if r["metric"].startswith("max_P"):
            continue
        lines.append(f"| {r['metric']} | {r['mean']:.3f} | {r['ci95_low']:.3f} to "
                     f"{r['ci95_high']:.3f} | {int(r['n_questions'])} |")
    lines += ["", "Precision ceiling (best possible mean if every relevant chunk were ranked first): "
              + ", ".join(f"P@{k} {summary.set_index('metric').loc[f'max_P@{k}', 'mean']:.3f}"
                          for k in KS), "",
              "Relevant chunks per question (count: questions): "
              + ", ".join(f"{int(k)}: {int(v)}" for k, v in dist.items()), ""]
    if len(no_rel):
        lines.append(f"{len(no_rel)} answerable question(s) have no relevant chunk anywhere: "
                     f"{', '.join(no_rel['id'])}. Their recall is undefined and left out of "
                     "the recall means; their precision counts as 0.")
    report = "\n".join(lines) + "\n"
    with open(os.path.join(args.outdir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(report)
    print(report)
    print("By category:")
    print(cats[["category", "n_questions", "P@5", "R@5", "Hit@5", "MRR@5", "note"]]
          .to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(f"\nSaved per_question.csv, summary.csv, by_category.csv and summary.md in {args.outdir}/")


# ---------------------------------------------------------------- CLI

def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("make-sheet", help="build the labelling workbook from chunks_<label>.csv")
    p.add_argument("retrieved", help="chunks_<label>.csv from retrieval_test.py")
    p.add_argument("--corpus", help="corpus_chunks.csv from retrieval_test.py --dump-corpus")
    p.add_argument("--out", default="labeling_sheet.xlsx")
    p.add_argument("--pool-depth", type=int, default=10,
                   help="also list retrieved ranks 6..N as recall candidates (default 10)")
    p.add_argument("--title", default="AskNEU retrieval relevance labelling")
    p.add_argument("--include-unanswerable", action="store_true",
                   help="also list unanswerable questions (by definition none of their chunks is relevant)")
    p.set_defaults(func=cmd_make_sheet)

    p = sub.add_parser("kappa", help="Cohen's kappa between rater1 and rater2")
    p.add_argument("sheet", help="the filled labeling_sheet.xlsx")
    p.add_argument("--out", help="optional CSV for the kappa table")
    p.set_defaults(func=cmd_kappa)

    p = sub.add_parser("export", help="write labels.csv from the adjudicated sheet")
    p.add_argument("sheet")
    p.add_argument("--out", default="labels.csv")
    p.add_argument("--single-rater", action="store_true",
                   help="accept rows that only rater1 filled (not recommended for the paper)")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("evaluate", help="compute Precision@k, Recall@k, Hit@k, MRR@5 with 95% CIs")
    p.add_argument("retrieved", help="chunks_<label>.csv")
    p.add_argument("labels", help="labels.csv from the export step")
    p.add_argument("--outdir", default="pr_results")
    p.add_argument("--title", default="Precision and recall results")
    p.add_argument("--strict", action="store_true", help="stop if any retrieved chunk is unlabelled")
    p.set_defaults(func=cmd_evaluate)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
