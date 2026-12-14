SAMPLE DATA - NOT REAL RESULTS

Everything in this folder is fake test data made by make_sample_data.py,
simulate_raters.py and simulate_adjudication.py. It only shows that
precision_recall_eval.py works. Never report any number from here in the paper.

Order of the test run:
  python make_sample_data.py
  python ../../precision_recall_eval.py make-sheet sample_chunks.csv --corpus sample_corpus.csv --out sample_labeling_sheet.xlsx
  python simulate_raters.py sample_labeling_sheet.xlsx sample_labeling_sheet_filled.xlsx
  python ../../precision_recall_eval.py kappa sample_labeling_sheet_filled.xlsx --out sample_kappa.csv
  python simulate_adjudication.py sample_labeling_sheet_filled.xlsx sample_labeling_sheet_adjudicated.xlsx
  python ../../precision_recall_eval.py export sample_labeling_sheet_adjudicated.xlsx --out sample_labels.csv
  python ../../precision_recall_eval.py evaluate sample_chunks.csv sample_labels.csv --outdir sample_output_NOT_REAL
