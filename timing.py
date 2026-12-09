import csv, json, time, statistics, urllib.request

URL = "https://amccp1clpb.execute-api.us-east-1.amazonaws.com/query"
rows = list(csv.DictReader(open("evaluation/NEU_real_test_questions_v3.csv", encoding="utf-8-sig")))
times = []
for r in rows:
    req = urllib.request.Request(URL, json.dumps({"query": r["question"]}).encode(), {"Content-Type": "application/json"})
    start = time.perf_counter()
    try:
        urllib.request.urlopen(req, timeout=35).read()
        times.append(time.perf_counter() - start)
        print(r["id"], round(times[-1], 3))
    except Exception as e:
        print(r["id"], "FAILED", e)
    time.sleep(9)
print("n", len(times), "median", round(statistics.median(times), 3), "p95", round(statistics.quantiles(times, n=20)[-1], 3))