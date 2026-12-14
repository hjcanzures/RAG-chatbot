# Draft Chapter 4 text: Precision@k and Recall@k

**How to use this draft.** Text in plain paragraphs is ready to paste after you fill the blanks. Every `[__]` is a number you get from `kappa.csv`, `pr_results/summary.md`, `pr_results/by_category.csv` or `pr_results/per_question.csv`. Lines in *italics* starting with "Note to team" are for you and should be deleted. Do not fill any blank from the sample run in `sample_data_NOT_REAL/`: those numbers are fake.

*Note to team: Tables 4.13a to 4.13c are in Section 4.5.2 (Performance Discussion, "Retrieval effectiveness"), not in 4.5.1. Section 4.5.1 only points to them under "Objective 4: Evaluation". The new tables below continue that numbering as 4.13d to 4.13f, so the List of Tables and the front-matter list need three new entries.*

---

## A. Changes to Section 4.2.5 Testing and Evaluation Setup

### A1. Table 4.5, row "Retrieval accuracy", column "Instrument or method"

Replace the last sentence ("Precision@5 requires relevance labels for all five passages.") with:

> Precision@k and Recall@k (k = 1, 3, 5) on the 72 answerable scraped-corpus questions, from two-rater chunk relevance labels.

### A2. Replace the Precision@k paragraph under "Retrieval and response metrics"

Old: "Precision@k = relevant retrieved chunks / k. This metric requires chunk-level relevance counts and was not calculated by the current first-hit evaluation."

New:

> Precision@k = relevant chunks among the top k retrieved chunks divided by k, averaged over answerable questions. It shows how much of what the retriever passes to the generator is useful.
>
> Recall@k = relevant chunks among the top k divided by all chunks in the corpus judged relevant to the question, averaged over answerable questions that have at least one relevant chunk. It shows how much of the available evidence the retriever found.
>
> Because most questions have only one to three relevant chunks, Precision@k has a ceiling below 1.0: a question with one relevant chunk can reach at most 0.20 at k = 5. For each question the ceiling is min(number of relevant chunks, k) / k, and the mean ceiling is reported with the results.

### A3. New paragraph after "Retrieval test set" (relevance labelling)

> Relevance labelling. Precision and recall were computed from a separate retrieval run on the scraped NEU corpus on [date] ([__] chunks in the index), using the same 90 questions (NEU_real_test_questions_v3.csv), cohere.embed-multilingual-v3 and S3 Vectors. For each of the 72 answerable questions, the run saved the ten nearest chunks with their vector keys and text (chunks_scraped90_pr.csv), and the full corpus was exported (corpus_chunks.csv). The top five chunks of each question (360 question-chunk pairs) formed the main labelling set. To find relevant chunks that were not retrieved, a candidate set was added: chunks at ranks 6 to 10 and every corpus chunk containing the question's must_contain phrase ([__] pairs). Raters could add further chunks they knew to be relevant.
>
> Two team members, [name] and [name], labelled every pair independently as relevant (1) or not relevant (0). A chunk was relevant if it stated at least one fact needed for the reference answer; for multi-part questions, a chunk supporting one part counted as relevant. Raters judged the chunk text and did not use distance or the automatic match flag. Agreement on the top-five set was measured with Cohen's kappa and percent agreement. Disagreements were resolved by discussion, and the agreed labels were used for all metrics. Unanswerable questions were not labelled, because no chunk can contain their answer.
>
> Metrics were averaged over questions. Ninety-five percent confidence intervals were obtained by a percentile bootstrap that resampled the 72 questions with replacement 10,000 times (seed 42). The corpus was not changed during labelling, because vector keys and chunk boundaries change when a document is re-ingested.

### A4. Edit the limitation paragraph at the end of 4.2.5

Old: "The labels have not been adjudicated by an independent reviewer, and complete retrieved passages were not annotated for semantic relevance."

New:

> The document/phrase hit rule used for Hit@k in Tables 4.13a to 4.13c has not been adjudicated by an independent reviewer. Precision@k and Recall@k use the two-rater chunk labels described above. Recall depends on how completely the candidate set covers the relevant chunks; a relevant chunk that was neither retrieved in the top ten, nor contained the must_contain phrase, nor known to the raters would be missed, which would overstate recall.

---

## B. New text and tables in Section 4.5.2, after Table 4.13c

> Precision and recall. Table 4.13d reports agreement between the two raters. On the top-five set, the raters agreed on [__] of 360 pairs ([__]%), with Cohen's kappa of [__], which is [slight / fair / moderate / substantial / almost perfect] agreement by the Landis and Koch scale. [__] disagreements were resolved by discussion. On the candidate set, agreement was [__]% and kappa [__]. *(Note to team: if percent agreement is high but kappa is low, add: "Kappa is lower than percent agreement because most pairs were labelled not relevant, which raises the agreement expected by chance.")*

| Label set | Pairs rated | Both relevant | Rater 1 only | Rater 2 only | Both not relevant | Agreement | Cohen's kappa | Interpretation |
|---|---|---|---|---|---|---|---|---|
| Top five (rank 1 to 5) | 360 | [__] | [__] | [__] | [__] | [__]% | [__] | [__] |
| Candidates (not in top five) | [__] | [__] | [__] | [__] | [__] | [__]% | [__] | [__] |

**Table 4.13d. Inter-rater agreement on chunk relevance labels (scraped corpus)**

*Note to team: every number in Table 4.13d is in kappa.csv.*

> Table 4.13e reports the retrieval metrics computed from the agreed labels. After adjudication, the 72 answerable questions had [__] relevant chunks in total: [__] questions had one, [__] had two, [__] had three and [__] had four or more. [__] question(s) had no relevant chunk in the corpus ([IDs]); these count as zero precision and are excluded from recall.

| Metric | k = 1 | k = 3 | k = 5 |
|---|---|---|---|
| Precision@k, mean (95% CI) | [__] ([__] to [__]) | [__] ([__] to [__]) | [__] ([__] to [__]) |
| Highest possible Precision@k (ceiling) | [__] | [__] | [__] |
| Recall@k, mean (95% CI) | [__] ([__] to [__]) | [__] ([__] to [__]) | [__] ([__] to [__]) |
| Hit@k from labels, mean (95% CI) | [__] ([__] to [__]) | [__] ([__] to [__]) | [__] ([__] to [__]) |
| Hit@k from the automatic rule, same run | [__]/72 | [__]/72 | [__]/72 |
| MRR@5 from labels (95% CI) | | | [__] ([__] to [__]) |

**Table 4.13e. Precision@k, Recall@k, Hit@k and MRR@5 on 72 answerable scraped-corpus questions (two-rater labels)**

*Note to team: rows 1 to 4 and MRR are in pr_results/summary.csv (the ceiling is the max_P@k row). The automatic-rule row is the hit@k printout of the same retrieval_test.py run.*

> Mean Precision@5 was [__] (95% CI [__] to [__]). This value is limited by the small number of relevant chunks per question: if every relevant chunk had been ranked first, the mean Precision@5 would have been [__]. Precision@5 therefore reached [__]% of its ceiling. Precision@1 was [__], meaning the first chunk was relevant for [__] of 72 questions. Recall@5 was [__], so the top five chunks contained on average [__]% of the relevant evidence in the corpus; Recall@1 was [__]. Hit@5 from the labels was [__], compared with [__]/72 under the automatic document/phrase rule on the same run. [Describe the difference: for example, "The labels found a relevant chunk for [IDs] that did not contain the exact must_contain phrase, and judged [IDs] not relevant although the phrase matched."]
>
> These metrics describe retrieval only. They do not show whether the generated answer used the relevant chunks correctly; that is covered by the live answer verdicts in Table 4.9b.

| Question category | Questions | P@1 | P@5 | R@5 | Hit@5 | MRR@5 |
|---|---|---|---|---|---|---|
| Direct factual | 45 | [__] | [__] | [__] | [__] | [__] |
| Paraphrase | 5 | [__] | [__] | [__] | [__] | [__] |
| Broad | 4 | [__] | [__] | [__] | [__] | [__] |
| Guardrail regression | 3 | [__] | [__] | [__] | [__] | [__] |
| Table lookup | 3 | [__] | [__] | [__] | [__] | [__] |
| Multi-part | 2 | [__] | [__] | [__] | [__] | [__] |
| Taglish | 2 | [__] | [__] | [__] | [__] | [__] |
| Other single-question categories (8) | 8 | [__] | [__] | [__] | [__] | [__] |
| All answerable | 72 | [__] | [__] | [__] | [__] | [__] |

**Table 4.13f. Precision, recall and hit rate by question category (scraped corpus, k as shown)**

*Note to team: the counts above are from NEU_real_test_questions_v3.csv. The eight single-question categories are informal, keywords only, typo, title trap, duplicate documents, time-sensitive, source anomaly and safety. by_category.csv lists them separately; either keep them as separate rows or average their eight per-question values from per_question.csv for the "Other" row. The bottom row is in summary.csv.*

> Note. Categories other than direct factual contain five or fewer questions, so their means can change by 0.20 or more with a single question and do not support conclusions about those question types. Confidence intervals are reported only for the overall means.

---

## C. Short updates elsewhere in Chapter 4 and Chapter 5

Objective 4 summary (the numbered list near the end of Chapter 4 and the conclusions), add one sentence after the scraped-corpus Hit@k and MRR figures:

> With two-rater chunk labels (Cohen's kappa [__]), mean Precision@1, @3 and @5 were [__], [__] and [__], against a Precision@5 ceiling of [__], and mean Recall@1, @3 and @5 were [__], [__] and [__].

Remove or rewrite every sentence that says Precision@5 was not or cannot be calculated. The PDF has them in Table 4.5, the Precision@k paragraph in 4.2.5, and the note after Table 4.13b ("Precision@5 cannot be reconstructed from first-hit ranks..."). For the mock corpus (Tables 4.13a and 4.13b), that sentence stays true, because the mock corpus was replaced and was not relabelled. Rephrase it as: "Precision@k and Recall@k were computed only for the scraped corpus (Table 4.13e); the mock corpus was retired before chunk labels were collected."
