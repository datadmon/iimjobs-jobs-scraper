"""IIMJobs scraper: run the hosted Apify Actor `data_daemon/iimjobs-jobs-scraper` and save the jobs as JSON and CSV.

    pip install "apify-client>=1.12.1,<3"
    export APIFY_TOKEN=...            # Apify Console > Settings > Integrations (free account works)
    python scrape.py --keyword "product manager" --city "Bangalore" --max 50
    python scrape.py --input examples/input.json    # any field of the Actor's input schema
    python scrape.py --keyword "product manager" --only-new my-feed   # daily: only jobs not delivered before

Unofficial; not affiliated with IIMJobs. Price: $5 per 1,000 jobs, full description included, plus $0.001 per run.
"""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile

from apify_client import ApifyClient

ACTOR = "data_daemon/iimjobs-jobs-scraper"
ACTOR_ID = "fEBnL9mUQr81TGuh4"
CSV_COLUMNS = ["id", "postedAt", "title", "company", "locations", "experienceMinYears", "experienceMaxYears", "salaryMinLpa", "salaryMaxLpa", "applicants", "skills", "url"]


def flat(value):
    if isinstance(value, dict):
        return value.get("name") or value.get("title") or json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "; ".join(str(flat(v)) for v in value)
    return "" if value is None else value


def valid_id(value):
    return isinstance(value, str) and value.isascii() and value.isalnum() and len(value) == 17


def stage(path, write, encoding="utf-8"):
    # Close and flush before replacing a previous successful file (including on Windows).
    with tempfile.NamedTemporaryFile(mode="w", encoding=encoding, newline="", dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    return tmp


def order(client, run_input, cap, pending):
    fingerprint = hashlib.sha256(json.dumps([ACTOR, run_input, cap], sort_keys=True, allow_nan=False).encode()).hexdigest()
    receipt = {"request": fingerprint, "runId": None}
    try:
        file = pending.open("x", encoding="utf-8")
    except FileExistsError:
        saved = json.loads(pending.read_text(encoding="utf-8"))
        if saved.get("request") != fingerprint:
            sys.exit(f"Another order is pending in {pending}. Resume it with the original arguments first.")
        receipt = saved
    else:
        # Reserve this output prefix before sending a paid request. A crash may leave the ID unknown.
        with file:
            json.dump(receipt, file, indent=2)
            file.flush()
            os.fsync(file.fileno())
        try:
            started = client.actor(ACTOR).start(run_input=run_input, max_total_charge_usd=cap)
            receipt["runId"] = started["id"]
        except Exception:
            sys.exit(f"Start unconfirmed. Check Runs in Apify Console and {pending} before ordering again.")
        if valid_id(receipt["runId"]):
            print(f"Run ID {receipt['runId']}. Keep {pending} until both downloads finish.", file=sys.stderr, flush=True)
            tmp = stage(pending, lambda f: json.dump(receipt, f, indent=2))
            try:
                tmp.replace(pending)
            finally:
                tmp.unlink(missing_ok=True)
    run_id = receipt.get("runId")
    if not valid_id(run_id):
        sys.exit(f"Check Runs in Apify Console and fill in runId in {pending} before retrying.")
    run = client.run(run_id).wait_for_finish()
    if not run or run.get("id") != run_id or run.get("actId") != ACTOR_ID or run.get("status") != "SUCCEEDED":
        sys.exit(f"Check run {run_id} in Apify Console. Kept {pending} and previous results.")
    return run


def read_all(dataset):
    rows = []
    expected = None
    while True:
        page = dataset.list_items(offset=len(rows), limit=1000, skip_empty=False, skip_hidden=True)
        if expected is None:
            expected = page.total
        if (page.offset != len(rows) or page.total != expected or len(rows) + len(page.items) > expected
                or (not page.items and len(rows) < expected)):
            sys.exit("Incomplete dataset. Retry the same command to resume this order.")
        if any(not isinstance(item, dict) or not item for item in page.items):
            sys.exit("Unexpected job data. Check the run in Apify Console.")
        rows.extend(page.items)
        if len(rows) == expected:
            return rows


def save(items, data, table):
    def write_csv(f):
        w = csv.writer(f)
        w.writerow(CSV_COLUMNS)
        for it in items:
            w.writerow([flat(it.get(c)) for c in CSV_COLUMNS])

    # Prepare both files before changing either destination. Keep the receipt until both renames finish.
    tmp_json = stage(data, lambda f: json.dump(items, f, ensure_ascii=False, indent=2))
    try:
        tmp_csv = stage(table, write_csv, "utf-8-sig")
        try:
            tmp_json.replace(data)
            tmp_csv.replace(table)
        finally:
            tmp_csv.unlink(missing_ok=True)
    finally:
        tmp_json.unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser(description="Scrape IIMJobs jobs to JSON and CSV")
    ap.add_argument("--keyword", action="append", help="search keyword (repeatable)")
    ap.add_argument("--city", action="append", help="city / location filter (repeatable)")
    ap.add_argument("--days", type=int, help="only jobs posted within N days")
    ap.add_argument("--max", type=int, default=50, help="max jobs in total (0 = no limit)")
    ap.add_argument("--only-new", metavar="FEED", help="return only jobs not delivered to this feed name before")
    ap.add_argument("--input", help="JSON file with the full Actor input (overrides the flags above)")
    ap.add_argument("--out", default="iimjobs-jobs", help="output file prefix")
    ap.add_argument("--max-cost", type=float, default=1.0, help="stop the run at this many USD")
    a = ap.parse_args()

    if a.input:
        run_input = json.loads(Path(a.input).read_text(encoding="utf-8"))
    else:
        run_input = {"maxJobs": a.max}
        if a.keyword:
            run_input["queries"] = a.keyword
        if a.city:
            run_input["locations"] = a.city
        if a.days:
            run_input["postedWithinDays"] = a.days
        if a.only_new:
            run_input.update({"onlyNewSinceLastRun": True, "stateName": a.only_new})

    token = os.environ.get("APIFY_TOKEN")
    if not token:
        sys.exit("Set APIFY_TOKEN (Apify Console > Settings > Integrations).")
    if not isinstance(run_input, dict) or not math.isfinite(a.max_cost) or a.max_cost <= 0:
        ap.error("Use a JSON input object and a finite positive USD limit")
    data, table, pending = (Path(a.out + suffix) for suffix in (".json", ".csv", ".pending.json"))
    if a.input and Path(a.input).resolve() in (data.resolve(), table.resolve(), pending.resolve()):
        ap.error("Choose an output prefix separate from the input file")
    data.parent.mkdir(parents=True, exist_ok=True)
    if any(p.exists() and not p.is_file() for p in (data, table, pending)):
        ap.error("Output paths must be files")
    client = ApifyClient(token, max_retries=0)
    # Client 1.12.1 treats a zero constructor argument as the default of eight retries.
    client.http_client.max_retries = 0
    run = order(client, run_input, a.max_cost, pending)
    print(f"Reading run {run['id']}. If interrupted, retry with the same arguments.", file=sys.stderr, flush=True)
    items = read_all(client.dataset(run["defaultDatasetId"]))
    save(items, data, table)
    pending.unlink()
    print(f"{len(items)} jobs -> {data}, {table}  (run {run['id']}: {run.get('statusMessage', '')})")

if __name__ == "__main__":
    main()
