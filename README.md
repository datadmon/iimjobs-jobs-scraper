# IIMJobs Scraper (Python): MBA, finance and management jobs to JSON and CSV

[![Run on Apify](https://img.shields.io/badge/Run%20on-Apify-00A67E?logo=apify&logoColor=white)](https://apify.com/data_daemon/iimjobs-jobs-scraper)
![Output](https://img.shields.io/badge/output-JSON%20%7C%20CSV%20%7C%20Excel-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Scrape **IIMJobs.com jobs** into JSON or CSV from Python: title, company with its AmbitionBox profile, city, experience range, **salary in LPA** when disclosed, mandatory skills, applicant and view counts and the **full job description**. Search by keyword, city and experience, or export the whole board (about 170 new jobs a day).

[IIMJobs](https://www.iimjobs.com) is India's job board for MBA, finance, consulting and management roles. This repository is a small, tested Python client for the hosted
**[IIMJobs Jobs Scraper – MBA, Finance & Management Jobs India](https://apify.com/data_daemon/iimjobs-jobs-scraper)** on Apify: no browser, proxy, login or scraper maintenance on your side. Price:
**$5 per 1,000 jobs, full description included, plus $0.001 per run**; Apify's free plan ($5 of credit every month) covers about 1,000 jobs.

## Quick start

```bash
pip install -r requirements.txt    # apify-client 1.12.1 to 2.x; version 3 returns objects
export APIFY_TOKEN=your_token      # Apify Console > Settings > Integrations
python scrape.py --keyword "product manager" --city "Bangalore" --max 40
```

`scrape.py` starts the Actor, waits for it and writes `iimjobs-jobs.json` (every field) and `iimjobs-jobs.csv`
(the main columns). For any other option, put the Actor input in a file and pass `--input`:

```bash
python scrape.py --input examples/input.json
```

```json
{
  "queries": [
    "product manager"
  ],
  "postedWithinDays": 7,
  "maxJobs": 5
}
```

A fresh invocation buys one run with a default limit of $1. Set `--max-cost` to change the limit.
A capped run may return fewer jobs. Check the final run message. Keep the same `--out` prefix on persistent storage
and run one process at a time. The script saves `<prefix>.pending.json` before ordering and removes it after both
downloads succeed. If a download fails, repeat the same command to resume the saved run.

If the receipt has a null `runId`, first check Runs in Apify Console for this Actor and input. Put the matching run ID
in that field as a JSON string and repeat the command. If you have confirmed that no order was accepted, move the
receipt aside before placing a new one. Inspect failed runs for partial results before deciding whether to buy again.
Keep the receipt and downloaded files private.

## Check or recover an order

To download a **successful run you already paid for**, copy its 17-character run ID from Apify Console. Use the same Actor and a fresh file prefix. This reads the existing run, dataset and summary. It never starts another order.

```bash
python scrape.py --recover-run RUN_ID --out private/recovered
```

A zero exit means the job IDs, dataset count and job event counts agree for that order and the run reported no delivery failure. A requested job limit can still leave more matches on the board. Check the run message for the applied limits.

A spending stop, unfinished search or failure to save the only-new history gives a nonzero exit. The script preserves the earlier JSON and CSV files. When it can verify the dataset, it saves available rows as `<prefix>.<run-id>.partial.json` and `.partial.csv` for review. The original pending receipt stays in place, so repeating that command cannot buy the same order again. Recovery to a different prefix leaves the original receipt untouched.

Close the JSON and CSV files before downloading. If a file is locked, close it and repeat the same command. The script tries to restore the earlier CSV if replacing the JSON fails. If it cannot restore the CSV, it reports the backup path ending in `.restore.csv`. Keep that file private. A power loss during replacement can still leave a mixed pair. Wait for a successful exit before reading either file. If a recovery download was interrupted after a file appeared, use the same run ID with a fresh prefix.

Read `RUN-SUMMARY` in Apify Console before starting another paid run. Keep the recovered job IDs even if the search stopped early. Some IDs may already be recorded by the feed. For a delivery with a persistent warning, use a new prefix only after you have checked which IDs to exclude. Keep all order files private.
## Sample output

A real run of [`examples/input.json`](examples/input.json) on 5 November 2026
([full JSON](examples/sample-output.json), [CSV](examples/sample-output.csv); descriptions shortened):

| postedAt | title | company | locations | experienceMinYears | experienceMaxYears |
|---|---|---|---|---|---|
| 2026-11-05 | Amgen - Manager - Global Product Supply Planning | Amgen | Hyderabad | 8 | 13 |
| 2026-11-02 | Keka - Manager - Product Marketing | Keka Technologies | Hyderabad, Bangalore | 8 | 11 |
| 2026-10-31 | Product Manager - Medical Education Technology | Karyarth Consultants | Hyderabad | 8 | 12 |
| 2026-10-31 | Piramal - Portfolio Manager - Personal Loan Product | Piramal Pharma Limited | Mumbai | 5 | 10 |
| 2026-11-04 | RBL Bank - Product Manager - Commercial Cards | RBL Bank | Gurgaon/Gurugram | 5 | 10 |

## Output fields

| Field | Description |
|---|---|
| `id`, `dedupKey`, `url` | IIMJobs job id, a stable `iimjobs:<id>` key for your own de-duplication, and the public job URL. |
| `title`, `designation`, `skills`, `mandatorySkills` | As tagged by the recruiter. |
| `experienceMinYears`, `experienceMaxYears` | Experience band in years. |
| `salaryHidden`, `salaryMinLpa`, `salaryMaxLpa` | Salary in LPA when disclosed. Most IIMJobs recruiters hide pay, so filter on `salaryHidden: false` for benchmarking. |
| `locations`, `remote`, `otherLocation` | Listed cities and a remote flag. |
| `applicants`, `views` | Applicant and view counts from the listing. |
| `postedAt` | ISO timestamp of the posting. |
| `description` | Full JD as HTML and plain text (`includeDescription: true`); `null` when the site has none. |
| `query`, `scrapedAt` | The keyword that found the job and the collection time. |

<!-- agent-recipes:start -->
## Use with AI agents

Load [IIMJobs jobs](https://apify.com/data_daemon/iimjobs-jobs-scraper) as **cited LangChain documents**, or run a daily only-new feed
with bounded pagination and a USD charge cap. Both [runnable recipes](examples/agents/README.md) include offline fixtures,
failure/resume tests and pinned dependencies; no LLM key is needed.
[India Jobs MCP](https://apify.com/data_daemon/india-jobs-mcp) is the ten-Indian-board alternative for agents
(WTTJ, Gupy and OnlineJobs.ph use their own filtered Apify MCP endpoints).
<!-- agent-recipes:end -->

## Daily feed of only new jobs

Already bought a trial? To keep that search, save the entire `nextRun.input` object from the trial’s `RUN-SUMMARY` as `private/search.json`. Check its job limits and use `--input private/search.json` in place of the search flags below. Keep its `skipJobIds` so the trial jobs stay excluded. A new feed starts with no history.

For a fresh search, check up to 40 product manager jobs posted in the last three days. At list price, one start and 40 jobs cost **$0.201**. An empty run costs $0.001.

```bash
python scrape.py --keyword "product manager" --only-new iimjobs-daily --days 3 --max 40 --max-cost 0.25 --out private/batch-01
```

**Exclude earlier purchases.** Put one ID in each array entry, for example `["123", "456"]`. An entry like `"123,456"` inside an array does not skip either job. Use a single list under `skipJobIds` and keep the IDs as strings when copying from a spreadsheet. If an earlier order used an ambiguous list, check the delivered IDs before spending again.

Use either the search flags or a complete input file. With `--input`, put the search, feed name, dates and row limits in JSON. Keep `--out` and `--max-cost` on the command line. A mixed command stops before ordering. Give each JSON key once. Only `--keyword` and, where supported, `--city` are repeatable. Older clients used the final value of a repeated option. Check the original order before retrying with just that value. Earlier versions ignored the search flags in file mode. To resume an earlier file order, first confirm its pending receipt is still present, then keep the JSON, cost limit and output prefix unchanged and omit the ignored flags. For a completed order with a blank keyword or location, check its run ID in Apify Console. Download it with `--recover-run RUN_ID` and a fresh `--out` prefix, leaving out the search flags and input file.

**If the download fails**, keep the private folder and retry the exact command with the same output prefix. Check the receipt first if its run ID is missing. On a temporary machine, restore that folder before retrying. Without the receipt a fresh start can cost money and the feed may skip jobs from the lost download. Use `--recover-run` if you already have the successful run ID.

**For the next paid order**, wait for a successful exit, check both files and use a fresh prefix such as `private/batch-02`. Keep the same feed name and use one process at a time. You pay no job charge for IDs the feed skips. A post can be new to your feed even if it was published days ago.

### How to check more than 40 jobs

`--max` limits the total across keywords. Each keyword has its own default limit of 40 even with `--max 0`. To check up to 150 jobs for one keyword over seven days, save this full input as `private/week.json`. Keep any `skipJobIds` you need if you are continuing a trial.

```json
{
  "queries": ["product manager"],
  "postedWithinDays": 7,
  "maxJobsPerQuery": 150,
  "maxJobs": 150,
  "onlyNewSinceLastRun": true,
  "stateName": "iimjobs-daily"
}
```

```bash
python scrape.py --input private/week.json --max-cost 0.80 --out private/week-01
```

This is a separate paid order. One start and 150 jobs cost **$0.751** at list price. The input file replaces the search flags. Keep `--max-cost` and `--out` on the command line. Check `RUN-SUMMARY.continueImport` for more matches if a limit was reached.

A new file order stops if a top-level field is unknown, the total limits conflict or a count is invalid. Use `maxJobs` for the total. Zero removes the total limit. For a whole-board search (`allJobs` or `*`), the board ignores `maxJobsPerQuery`. Omit it or give a positive `maxJobs`. Otherwise the per-query limit must be at least one. Use 1 to 365 for `postedWithinDays` or leave it out. Check new fields in Apify Console if your client is older. A matching receipt can still fetch an earlier order.

## Other ways to call it

**curl**, one request that runs the Actor and returns the rows:

```bash
curl -X POST "https://api.apify.com/v2/acts/data_daemon~iimjobs-jobs-scraper/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" -H "Content-Type: application/json" \
  -d '{"queries": ["product manager"], "postedWithinDays": 7, "maxJobs": 5}'
```

**Apify CLI:** `apify call data_daemon/iimjobs-jobs-scraper --input-file examples/input.json`

**No code:** open the [Actor page](https://apify.com/data_daemon/iimjobs-jobs-scraper), fill the form and export to CSV/Excel, or connect it to Google Sheets,
Zapier, Make or n8n. AI agents can call it as an MCP tool: `https://mcp.apify.com/?tools=data_daemon/iimjobs-jobs-scraper`, with an Apify token as bearer token.

## FAQ

### Is there an official IIMJobs API?

No public one. IIMJobs (part of Info Edge since 2019) has no documented job-search API for third parties. This repo calls a hosted Apify Actor that reads IIMJobs' public job search, so you get JSON without maintaining a scraper.

### Can I get every IIMJobs job, not only one keyword?

Yes: `"allJobs": true` with `postedWithinDays` exports the whole board for that window (about 170 new jobs a day).

### Does it also cover Hirist.tech?

Hirist is IIMJobs' sister board for tech jobs and has its own Actor with the same output schema: [Hirist Jobs Scraper](https://apify.com/data_daemon/hirist-jobs-scraper).

### Is it legal to scrape IIMJobs?

The Actor reads only public job listings, without logging in, at a polite request rate, and returns job and company
data, not personal profiles. Check the rules that apply to your use of the data in your jurisdiction.

## Related

- [Hirist Jobs Scraper (Hirist.tech) – India IT & Tech Jobs API](https://apify.com/data_daemon/hirist-jobs-scraper)
- [Naukri Jobs Scraper – India Jobs API with Salary (LPA)](https://apify.com/data_daemon/naukri-jobs-scraper)
- [Foundit Jobs Scraper | foundit.in (Monster India) Jobs API](https://apify.com/data_daemon/foundit-jobs-scraper)
- [India Jobs Feed | Naukri + 9 Indian Job Boards in One API](https://apify.com/data_daemon/india-jobs-feed)
- [India Job Alerts](https://github.com/datadmon/india-job-alerts): new jobs from seven Indian boards every morning via GitHub Actions
- [All Daemon Data Actors](https://apify.com/data_daemon)

Unofficial project, not affiliated with IIMJobs. Issues and questions: open an issue here or on the
[Actor's Issues tab](https://apify.com/data_daemon/iimjobs-jobs-scraper/issues).
