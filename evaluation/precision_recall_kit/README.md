# Precision@k and Recall@k for the AskNEU retrieval test

This kit adds Precision@k and Recall@k (k = 1, 3, 5) to the retrieval evaluation in Section 4.2.5 and Section 4.5.2 of the paper. It was fitted to the real files in the team's repository (`evaluation/retrieval_test.py`, `evaluation/NEU_real_test_questions_v3.csv`, `results_real_v2.csv`).

> **In this repository** the two scripts are already in place: `evaluation/retrieval_test.py` (with the changes below applied) and `evaluation/precision_recall_eval.py`. Run the commands below from `evaluation/`.

> **Everything in `sample_data_NOT_REAL/` is made up.** It exists only to show that the script works. Its question IDs start with `SAMPLE-` and its documents are called `SAMPLE_doc1.docx` and so on. Never copy a sample number into the paper.

## What is in the kit

| File | What it is |
|---|---|
| `evaluation/retrieval_test.py` | The team's script with two small additions: it now saves every retrieved chunk, and it can save the whole corpus. The old output (`results_<label>.csv`) is unchanged. |
| `retrieval_test.patch` | The same changes as a diff, so you can see exactly which lines changed. |
| `evaluation/precision_recall_eval.py` | The new script. It builds the labelling sheet, computes Cohen's kappa, exports the agreed labels, and computes the metrics with 95% confidence intervals. |
| `sample_data_NOT_REAL/` | Fake data and fake outputs from a full test run. |
| `chapter4_precision_recall_draft.md` | Draft paper text and empty tables for Chapter 4. |

## Why the current results cannot give precision or recall

`retrieval_test.py` stops at the **first** chunk that passes the automatic rule (`expected_doc` + `must_contain`). It never looks at, or saves, the other four chunks. So we know *where the first hit was*, but not *how many of the five chunks were useful*.

- **Precision@k** = (relevant chunks in the top k) ÷ k. "Of what we retrieved, how much was useful?" It needs a yes/no judgement for every one of the top k chunks.
- **Recall@k** = (relevant chunks in the top k) ÷ (all relevant chunks for that question in the whole corpus). "Of everything useful in the corpus, how much did we retrieve?" It also needs the full list of relevant chunks, including ones that were never retrieved.
- **Hit@k** = 1 if at least one relevant chunk is in the top k. **MRR@5** = 1 ÷ rank of the first relevant chunk (0 if none in the top 5). These are the same metrics as in the paper, but now computed from human labels instead of the substring rule, so they can differ a little from Table 4.13c.

The automatic rule is not good enough for precision: a chunk can be useful without containing the exact `must_contain` phrase. That is why people have to label the chunks.

## Step by step

All commands run inside the `evaluation` folder. Install once: `pip install pandas numpy openpyxl` (plus what `retrieval_test.py` already needs: `boto3 python-dotenv`).

### Step 1. Replace `retrieval_test.py` and re-run retrieval

Copy `evaluation/retrieval_test.py` from this kit over the one in the repo (or apply `retrieval_test.patch` with `git apply retrieval_test.patch` from the repo root). The changes are:

1. After the usual `results_<label>.csv`, it writes **`chunks_<label>.csv`**: one row per question **and** retrieved chunk, with `rank`, `chunk_id` (the S3 Vectors key, `doc_id#chunk_index`), `source_document`, `section`, `kind`, `distance`, `matches_auto_rule` and the full `chunk_text`.
2. A new option `--dump-corpus corpus_chunks.csv` saves **every** chunk in the index (no embeddings, just ID, document, section and text). It uses `list_vectors`, so the AWS user also needs `s3vectors:ListVectors`.

Run it on the current scraped NEU index:

```
python retrieval_test.py NEU_real_test_questions_v3.csv --k 10 --label scraped90_pr --dump-corpus corpus_chunks.csv
```

`--k 10` retrieves ten chunks instead of five. The new metrics still use only ranks 1 to 5, but ranks 6 to 10 become extra candidates for recall (see Step 2). In the old printout, hit@1/3/5 are unaffected, but "By category" and the MRR line now count hits down to rank 10, and `rank_of_first_hit` can be 6 to 10. If you need the old-style numbers exactly, also run once with `--k 5` and a different `--label`.

**Check before you continue:** compare the new `results_scraped90_pr.csv` with `results_real_v2.csv` (the file behind Table 4.13c: 54 rank-1, 12 rank-2, 4 rank-3, 1 rank-5, 1 miss). If the ranks changed, the index or documents changed since then, and the paper must report the new run's Hit@k and MRR next to the new precision and recall so that all numbers come from the same run.

**Important:** chunk IDs only make sense for the index as it is now. If anyone re-uploads or re-chunks a document, the IDs and the chunks change and the labels no longer match. Freeze the corpus until labelling is finished, and write the date and chunk count in the paper.

### Step 2. Build the labelling sheet

```
python precision_recall_eval.py make-sheet chunks_scraped90_pr.csv --corpus corpus_chunks.csv --out labeling_sheet.xlsx
```

The workbook has four sheets:

- **README**: the rules for the raters. Read it together before you start.
- **Labels**: one row per answerable question and top-5 chunk (72 × 5 = 360 rows). The raters fill `rater1` and `rater2` with 1 (relevant) or 0 (not relevant). `agree?` turns red with DISAGREE when they differ. `final` is for the agreed value after discussion.
- **Extra relevant chunks**: chunks that were **not** in the top 5 but might be relevant: ranks 6 to 10, and every chunk in the corpus that contains the question's `must_contain` phrase. Raters label these the same way, and can add rows by hand for any other relevant chunk they know (type the `id` and the `chunk_id` from `corpus_chunks.csv`). This list is what makes recall possible.
- **Kappa**: Cohen's kappa, calculated live with Excel formulas as the raters type.

Unanswerable questions are left out because none of their chunks can be relevant. (Use `--include-unanswerable` if your adviser wants them shown.)

If you skip `--corpus` and run with `--k 5`, the extra sheet is empty and recall only counts relevant chunks that were already retrieved. Recall would then be too high, so do not report it that way.

### Step 3. Two people label independently

Make two copies of the file. Rater 1 fills only `rater1`, rater 2 fills only `rater2`, without talking about individual chunks. Agree on the definition of "relevant" first (the README sheet has a suggested one) and write it in the paper. Then paste rater 2's column into rater 1's file.

Check agreement:

```
python precision_recall_eval.py kappa labeling_sheet.xlsx --out kappa.csv
```

This prints the 2×2 table, percent agreement, Cohen's kappa with its Landis and Koch label, and every disagreement. It should match the Kappa sheet in Excel (we checked this on the sample: both gave 0.775).

**About kappa.** Kappa corrects percent agreement for agreement by luck. When almost all chunks are 0, chance agreement is high, so kappa can be low even when raters agree 90% of the time. The sample shows this: on the extra-chunks sheet the raters agreed on 91% of rows but kappa was only 0.47. Always report percent agreement and kappa together.

### Step 4. Settle disagreements and export

The raters meet, discuss each DISAGREE row, and type the agreed value in `final`. Then:

```
python precision_recall_eval.py export labeling_sheet.xlsx --out labels.csv
```

It refuses to export while any row has no agreed label, and lists those rows. `labels.csv` has three columns: `id`, `chunk_id`, `relevant`.

### Step 5. Compute the metrics

```
python precision_recall_eval.py evaluate chunks_scraped90_pr.csv labels.csv --outdir pr_results --title "Scraped NEU corpus, run of <date>"
```

It writes four files to `pr_results/`:

- `per_question.csv`: one row per answerable question with P@1/3/5, R@1/3/5, Hit@1/3/5, MRR@5, the number of relevant chunks in the corpus, and `max_P@k`, the best precision that question could possibly get.
- `summary.csv` and `summary.md`: the mean of each metric over questions with a **95% bootstrap confidence interval**. The script resamples the 72 questions with replacement 10,000 times (fixed seed 42, so the numbers repeat exactly) and takes the 2.5th and 97.5th percentiles of the mean.
- `by_category.csv`: the same means per question category, with a warning on every category with fewer than 5 questions. Twelve of the fifteen categories in the scraped set have 1 to 4 questions, so do not draw conclusions from those rows.

Use `--strict` to stop if any retrieved chunk has no label. Without it, unlabelled chunks count as not relevant and the script warns you.

## Reading the numbers: why Precision@5 is low on purpose

Most questions in the test set have only one to three relevant chunks in the whole corpus. If a question has one relevant chunk, the **best possible** Precision@5 is 1/5 = 0.20, even if retrieval is perfect. With two relevant chunks, the best is 0.40. So a Precision@5 of 0.28 does **not** mean "72% of retrieval is wrong". The script reports this ceiling (`max_P@k`) so the paper can compare Precision@5 with what was achievable. Recall@5 and Hit@5 are the better measures of "did we get what was needed"; Precision@1 and MRR tell you whether the best chunk came first.

## How the sample test was done

`sample_data_NOT_REAL/make_sample_data.py` made 30 fake answerable and 5 fake unanswerable questions over 6 fake documents, with 1 to 3 relevant chunks each and the top 20 retrieved chunks. `simulate_raters.py` filled the sheet with two fake raters who each make a few random mistakes, and `simulate_adjudication.py` filled `final` for the disagreements. We then ran `kappa`, `export` and `evaluate`, checked the means against a separate hand calculation, checked a tiny hand-made case, and opened the workbook in LibreOffice to confirm the Excel kappa formulas give the same kappa as Python. The outputs in `sample_output_NOT_REAL/` are therefore a working example, **not** results.

## If you want the changes in the repository directly

The repository was read from GitHub, but nothing was changed there. If the team wants these files added to the repo, ask for a pull request.
