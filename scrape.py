"""IIMJobs scraper: run the hosted Apify Actor `data_daemon/iimjobs-jobs-scraper` and save the jobs as JSON and CSV.

    pip install "apify-client>=1.12.1,<3"
    export APIFY_TOKEN=...            # Apify Console > Settings > Integrations (free account works)
    python scrape.py --keyword "product manager" --city "Bangalore" --max 40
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


EXCLUSION_KEYS = ('skipJobIds', 'excludeJobIds', 'skipJobIDs')


def excluded_jobs(request):
    """Return the exact IDs the Actor can recognize, or stop on an ambiguous exclusion list."""
    import re

    given = None
    for key in EXCLUSION_KEYS:
        if key not in request:
            continue
        values = request[key]
        if isinstance(values, str):
            # A scalar string is split by the Actor. An array entry is always a single ID.
            values = [x for x in re.split(r"[ \r\n\t\f\v,;]+", values) if x]
        if not isinstance(values, list):
            raise ValueError("Give an array with one numeric job ID per entry.")
        wanted = set()
        for item in values:
            if type(item) in (int, float) and 0 < item <= 9007199254740991 and int(item) == item:
                item = str(int(item))
            if not isinstance(item, str) or not re.fullmatch(r"[1-9][0-9]*", item.strip(" \r\n\t\f\v")):
                raise ValueError("Copy each job ID as a separate entry, for example [\"123\", \"456\"].")
            wanted.add(item.strip())
        if given is not None and given != wanted:
            raise ValueError(f"Different exclusion lists. Combine the IDs under {EXCLUSION_KEYS[0]} only.")
        given = wanted
    return given or set()


def exclusion_problem(request):
    try:
        excluded_jobs(request)
    except ValueError as problem:
        return str(problem)
    return None


class Once(argparse.Action):
    """Keep the second occurrence of an order option from silently replacing the first."""

    def __call__(self, parser, namespace, values, option_string=None):
        seen = vars(namespace).setdefault("_given", set())
        if self.dest in seen:
            parser.error(f"Give {self.option_strings[0]} only once. Check any earlier receipt before retrying.")
        seen.add(self.dest)
        setattr(namespace, self.dest, values)


def read_search(path):
    problem = None

    def collect(pairs):
        nonlocal problem
        values = dict(pairs)
        if len(values) != len(pairs):
            problem = "Repeated JSON field. Give each key only once, including in nested settings."
        return values

    try:
        request = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=collect)
    except (ValueError, OSError):
        sys.exit("Cannot read the input file as JSON. Check its path and contents. No order sent.")
    return request, problem


# Published IIMJobs fields and the historical names understood by this release.
SEARCH_KEYS = {
    "site", "queries", "allJobs", "locations", "minExperience", "maxExperience", "postedWithinDays",
    "includeDescription", "maxJobsPerQuery", "maxJobs", "skipJobIds", "onlyNewSinceLastRun",
    "stateName", "proxyConfiguration", "excludeJobIds", "skipJobIDs", "onlyNewJobs", "onlyNew",
    "monitorKey", "fullBoard", "everyJob", "stateKey", "query", "keywords", "keyword", "search",
    "searchTerms", "q", "maxResults", "maxItems", "limit",
}


def count(value):
    # The hosted Actor also accepts base-ten digits with an optional zero fractional part.
    if isinstance(value, str):
        digits, point, fraction = value.strip().partition(".")
        if not digits.isascii() or not digits.isdigit() or (point and (not fraction or fraction.strip("0"))):
            return None
        digits = digits.lstrip("0") or "0"
        if len(digits) > 16:
            return None
        value = int(digits)
    if type(value) in (int, float) and 0 <= value <= 9007199254740991 and value == int(value):
        return int(value)
    return None


def whole_board(request):
    for key in ("allJobs", "fullBoard", "everyJob"):
        value = request.get(key)
        if isinstance(value, str):
            if value.strip().lower() not in ("", "false", "0", "no", "off"):
                return True
        elif isinstance(value, (int, float)) and value:
            return True
    for key in ("queries", "query", "keywords", "keyword", "search", "searchTerms", "q"):
        terms = request.get(key)
        if isinstance(terms, str):
            terms = terms.replace("\n", ",").split(",")
        if isinstance(terms, list) and any(isinstance(t, str) and t.strip() == "*" for t in terms):
            return True
    return False


def order_problem(request):
    if request.keys() - SEARCH_KEYS:
        return "Unrecognized JSON field. Check the current input fields. The total job limit is maxJobs."
    totals = {count(request[k]) for k in ("maxJobs", "maxResults", "maxItems", "limit") if k in request}
    if None in totals or len(totals) > 1:
        return "Give one whole-number total in maxJobs. Zero removes the total limit."
    if "maxJobsPerQuery" in request:
        if not count(request["maxJobsPerQuery"]):
            return "Use a positive whole number for maxJobsPerQuery."
        if whole_board(request) and not (totals - {0}):
            return "A whole-board order ignores maxJobsPerQuery. Set a positive maxJobs or remove the per-query limit."
    if "postedWithinDays" in request and not 1 <= (count(request["postedWithinDays"]) or 0) <= 365:
        return "Use 1 through 365 for postedWithinDays, or omit that field."
    return None


def order(client, run_input, cap, pending, parse_problem=None):
    fingerprint = hashlib.sha256(json.dumps([ACTOR, run_input, cap], sort_keys=True, allow_nan=False).encode()).hexdigest()
    receipt = {"request": fingerprint, "runId": None}
    problem = parse_problem or order_problem(run_input) or exclusion_problem(run_input)
    if problem:
        # A previously accepted order can still be downloaded. Never open a new receipt on this path.
        if not pending.is_file():
            sys.exit(f"{problem} No order sent. Check any earlier run before retrying.")
        file = None
    else:
        try:
            file = pending.open("x", encoding="utf-8")
        except FileExistsError:
            file = None
    if file is None:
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
            replace_pair(tmp_json, data, tmp_csv, table)
        finally:
            tmp_csv.unlink(missing_ok=True)
    finally:
        tmp_json.unlink(missing_ok=True)


def replace_pair(tmp_json, data, tmp_csv, table):
    """Keep the previous pair intact on ordinary write failures, including a locked spreadsheet."""
    import shutil

    backup = None
    try:
        if table.exists():
            with table.open("rb") as src, tempfile.NamedTemporaryFile(
                mode="wb", dir=table.parent, suffix=".restore.csv", delete=False
            ) as copy:
                backup = Path(copy.name)
                shutil.copyfileobj(src, copy)
                copy.flush()
                os.fsync(copy.fileno())
        try:
            # Try the CSV first. A spreadsheet may have it open on Windows.
            tmp_csv.replace(table)
            tmp_json.replace(data)
        except BaseException:
            # Only undo the first rename if it happened and the second one did not.
            if not tmp_csv.exists() and tmp_json.exists():
                try:
                    if backup is None:
                        table.unlink(missing_ok=True)
                    else:
                        backup.replace(table)
                        backup = None
                except OSError as error:
                    prior = f" Prior CSV kept at {backup}." if backup is not None else ""
                    backup = None
                    raise RuntimeError(f"Files may describe different runs.{prior} Close both files and retry the same command.") from error
            raise
    finally:
        if backup is not None:
            backup.unlink(missing_ok=True)


def delivery_problem(client, run, rows, request):
    """A successful Actor can still have stopped before delivering the requested search."""
    ids = set()
    for row in rows:
        key = row.get("id")
        if (type(key) not in (str, int) or not str(key).isascii() or not str(key).isdigit()
                or not str(key).strip("0") or str(key) in ids
                or not isinstance(row.get("title"), str) or not row["title"].strip()):
            return "A job has a missing or repeated ID or no title."
        ids.add(str(key))
    store = run.get("defaultKeyValueStoreId")
    if not valid_id(store):
        return "Missing summary store."
    try:
        record = client.key_value_store(store).get_record("RUN-SUMMARY")
    except Exception:
        return "Cannot read RUN-SUMMARY. Check read access to this run's key-value store."
    summary = record.get("value") if isinstance(record, dict) else None
    if not isinstance(summary, dict):
        return "Missing RUN-SUMMARY."
    if request is not None:
        try:
            excluded = excluded_jobs(request)
        except ValueError:
            return "Cannot verify the earlier exclusion list. Compare the delivered IDs before ordering again."
        if not ids.isdisjoint(excluded):
            return "The dataset contains a job you asked to skip. Check the original order and the delivered IDs."
    site = summary.get("site")
    if ACTOR.endswith("/iimjobs-jobs-scraper"):
        if site not in ("iimjobs", "hirist") or (request is not None and site != request.get("site", "iimjobs")):
            return "The board does not match the request."
        cap = "maxJobs"
    else:
        if site != "onlinejobs.ph":
            return "The board does not match the request."
        cap = "maxResults"
    if request is not None:
        limit = request.get(cap)
        if type(limit) is int and limit > 0 and len(rows) > limit:
            return "More jobs arrived than the requested limit."
        if request.get("onlyNewSinceLastRun") is True and summary.get("mode") != "only-new":
            return "The run did not confirm only-new mode."
    charges, expected = run.get("chargedEventCounts"), summary.get("charged")
    if not isinstance(charges, dict) or not isinstance(expected, dict):
        return "Missing job event counts."
    counts = (summary.get("new"), expected.get("job"), charges.get("job", 0))
    if any(type(n) is not int or n != len(rows) for n in counts):
        return "Job events, summary and dataset counts disagree."
    stopped = summary.get("stoppedEarly")
    if not isinstance(stopped, dict) or not {"costLimit", "runTimeout", "siteUnreachable"}.issubset(stopped):
        return "Cannot verify the stopping conditions."
    if any(type(v) is not bool for v in stopped.values()):
        return "Unexpected stopping conditions."
    if stopped.get("memoryWrite") or stopped.get("stateSaveFailed") or summary.get("unsavedJobIds"):
        return "Some paid jobs may be absent from the feed history. Keep their IDs before another run."
    if stopped["costLimit"]:
        return "The run reached the spending limit."
    if any(stopped.values()):
        return "The search or the only-new history could not finish."
    if any(summary.get(k) for k in ("failures", "failedSearches", "truncatedSearches", "cappedSearches",
                                    "deferredDetails", "jobPagesFailed", "deferredJobIds", "partial")):
        return "At least one search or job detail was incomplete."
    status = summary.get("status")
    if not isinstance(status, str) or not status.strip():
        return "Missing delivery status."
    text = (status + " " + str(run.get("statusMessage") or "")).lower()
    if any(term in text for term in ("stopped early", "unexpected error", "could not be saved", "memory cannot be saved",
                                    "could not save", "failed to save", "run failed", "aborted.")):
        return "The run reported an error. Check RUN-SUMMARY for recovery instructions."
    return None


def finish_download(client, run, data, table, pending, request):
    dataset_id = run.get("defaultDatasetId")
    if not valid_id(dataset_id):
        sys.exit("Missing dataset ID. Check the run before ordering again.")
    dataset = client.dataset(dataset_id)
    info = dataset.get()
    if (not isinstance(info, dict) or info.get("id") != dataset_id or info.get("actRunId") != run["id"]
            or type(info.get("itemCount")) is not int or info["itemCount"] < 0):
        sys.exit("Cannot confirm the dataset belongs to this order. Previous results kept.")
    rows = read_all(dataset)
    if len(rows) != info["itemCount"]:
        sys.exit("The dataset changed during the download. Retry with the same arguments.")
    problem = delivery_problem(client, run, rows, request)
    if problem:
        prefix = data.stem + "." + run["id"] + ".partial"
        recovered = (data.with_name(prefix + ".json"), table.with_name(prefix + ".csv"))
        if not any(path.exists() for path in recovered):
            save(rows, *recovered)
            print(f"{len(rows)} rows for review -> {recovered[0]}, {recovered[1]}", file=sys.stderr)
        else:
            print("Earlier partial files kept. Use --recover-run with a new --out prefix for another copy.", file=sys.stderr)
        sys.exit(f"Partial delivery for {run['id']}. {problem} Keep earlier results. Check the run before another order.")
    save(rows, data, table)
    if pending is not None:
        pending.unlink()
    print(f"{len(rows)} jobs -> {data}, {table}  (run {run['id']}: {run.get('statusMessage', '')})")


def recover_run(client, run_id, data, table, pending):
    if not valid_id(run_id) or any(path.exists() for path in (data, table, pending)):
        sys.exit("Use a valid 17-character run ID and a fresh --out prefix for --recover-run.")
    run = client.run(run_id).get()
    if not run or run.get("id") != run_id or run.get("actId") != ACTOR_ID or run.get("status") != "SUCCEEDED":
        sys.exit("This is not a successful run of this Actor. Check it in Apify Console.")
    finish_download(client, run, data, table, None, None)


def main():
    ap = argparse.ArgumentParser(description="Scrape IIMJobs jobs to JSON and CSV")
    ap.add_argument("--keyword", action="append", help="search keyword (repeatable)")
    ap.add_argument("--city", action="append", help="city / location filter (repeatable)")
    ap.add_argument("--days", action=Once, type=int, help="only jobs posted within N days")
    ap.add_argument("--max", action=Once, type=int, default=None, help="max jobs in total (0 removes the total cap, default 40 per keyword)")
    ap.add_argument("--only-new", action=Once, metavar="FEED", help="return only jobs not delivered to this feed name before")
    ap.add_argument("--input", action=Once, help="full JSON input, without search flags")
    ap.add_argument("--out", action=Once, default="iimjobs-jobs", help="output file prefix")
    ap.add_argument("--max-cost", action=Once, type=float, default=1.0, help="stop the run at this many USD")
    ap.add_argument("--recover-run", action=Once, metavar="RUN_ID", help="read a completed run to a fresh prefix without buying another")
    a = ap.parse_args()
    if not a.out.strip():
        ap.error("Choose a nonempty output prefix.")
    if a.input is not None and not a.input.strip():
        ap.error("Choose an input file or omit --input.")
    fields = (a.keyword, getattr(a, "city", None), a.days, a.max, a.only_new)
    selected = any(value is not None for value in fields)
    if a.recover_run is not None and (selected or a.input):
        ap.error("Use --recover-run with a fresh --out prefix and no search flags or input file.")
    if a.input and selected:
        ap.error("Put the whole search in --input or use search flags alone. No order sent. Check any pending receipt before retrying.")
    if a.max is None:
        a.max = 50
    if not a.input and a.recover_run is None:
        for field, values in (("--keyword", a.keyword), ("--city", getattr(a, "city", None))):
            if any(not value.strip() for value in values or ()):
                ap.error(f"Give each {field} a nonempty value or leave it out. For an earlier purchase, check its receipt before ordering again.")
        if a.only_new is not None and not a.only_new.strip():
            ap.error("Name the feed after --only-new, or omit it to buy a fresh export.")
        if a.max < 0:
            ap.error("--max must be zero or positive.")
        if a.days is not None:
            if ACTOR.endswith("/iimjobs-jobs-scraper") and not 1 <= a.days <= 365:
                ap.error("--days must be between 1 and 365.")
            if a.days < 0:
                ap.error("--days cannot be negative.")

    parse_problem = None
    if a.input:
        run_input, parse_problem = read_search(a.input)
    else:
        run_input = {"maxJobs": a.max}
        if a.keyword:
            run_input["queries"] = a.keyword
        if a.city:
            run_input["locations"] = a.city
        if a.days is not None:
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
    if a.recover_run is not None:
        return recover_run(client, a.recover_run, data, table, pending)
    run = order(client, run_input, a.max_cost, pending, parse_problem)
    print(f"Reading run {run['id']}. If interrupted, retry with the same arguments.", file=sys.stderr, flush=True)
    finish_download(client, run, data, table, pending, run_input)

if __name__ == "__main__":
    main()
