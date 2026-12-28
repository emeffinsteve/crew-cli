# Receipt sync (example)

A small, idempotent toolkit that attaches email receipts to Crew transactions
through the `crew` CLI. It finds purchases, looks for a matching receipt email,
renders the email to a PDF (or uses a saved PDF attachment), uploads it with
`crew transactions upload-receipt`, and records what it did so later runs
skip receipts it already uploaded. Run one sync at a time; the state file is
not locked.

Everything here is an example. It holds no account data. All inputs, outputs,
rendered receipts, and state live in a local data directory that is gitignored.

## Requirements

- Python 3.11+
- The `crew` CLI, logged in (`crew --help`)
- Chrome or Chromium for rendering emails to PDF (override with `--chrome-bin` or `CHROME_BIN`)
- Receipt emails exported to JSON from whatever mail tool you use

## Data directory

Every script reads and writes one data directory:

- `--data-dir DIR` (aliases: `--state-dir`, `--output-dir`)
- otherwise `$CREW_RECEIPT_SYNC_DIR`
- otherwise `./receipt-sync-data`

The `crew` binary is found on `PATH`; override it with `--crew-bin`.

Files in the data directory:

| File | Written by | Contents |
|---|---|---|
| `txns.json` | `fetch_crew_txns.py` | Transactions in the date window |
| `purchases.json` | `summarize_purchases.py` | External debits (card, credit, ACH) |
| `email_index.json` | you | Thread summaries: `thread_id`, `subject`, `snippet`, `participants`, `last_message_at` |
| `candidate_matches.json` | `find_candidates.py` | Candidate threads per purchase |
| `fetched_threads*.json` | you | Full threads keyed by thread id, each with `messages` |
| `receipts/` | `match_and_upload.py` | Rendered PDFs. Save a real PDF attachment as `att_key_<key>.pdf`, where the key is the first 16 hex characters of the SHA-256 of the message id (`message_file_key()` in `match_and_upload.py`). `att_id_<message_id>.pdf` also works when the id is filename-safe |
| `state.json` | `match_and_upload.py` | Per-transaction status and used message ids |

## Merchant aliases

Built-in aliases cover a few national brands only (for example `amazon`,
`walmart`, `apple`, `uber`, `target`). A transaction whose title has no alias
falls back to matching the first word of its title.

Add your own merchants with `--aliases`. See [aliases.example.json](aliases.example.json):

```json
{
  "aliases": {
    "example store": ["example store", "examplestore"]
  },
  "long_ship_merchants": ["example store"]
}
```

Keys are transaction titles (lowercased). Values are substrings to look for in
the email sender and subject. `long_ship_merchants` lists merchants whose
receipt email can arrive up to 10 days before the charge posts (default window
is 6 days). A plain `{"merchant": ["keyword"]}` object also works.

## Run

```bash
cd examples/receipt-sync
export CREW_RECEIPT_SYNC_DIR=./receipt-sync-data

# 1. Pull transactions for a date window
python3 fetch_crew_txns.py --since 2026-01-01 --until 2026-01-31

# 2. Keep only external debit purchases
python3 summarize_purchases.py

# 3. Export email thread summaries to $CREW_RECEIPT_SYNC_DIR/email_index.json,
#    then list candidate threads to fetch
python3 find_candidates.py --aliases my-aliases.json

# 4. Fetch those threads into fetched_threads*.json (and save any PDF
#    attachments under receipts/, see the table above)

# 5. Preview matches (dry run)
python3 match_and_upload.py --aliases my-aliases.json

# 6. Render and upload verified matches
python3 match_and_upload.py --aliases my-aliases.json --yes

# 7. Report coverage (reads live from crew by default)
python3 verify_report.py --since 2026-01-01 --until 2026-01-31
```

## Matching rules

A message matches a purchase only when all of these hold:

- the merchant alias appears in the sender or subject,
- the exact amount appears in the sender, subject, or body,
- the email date is within the window (6 days before to 4 days after, 10 days
  before for long-ship merchants, 6 days after for ACH),
- the subject is not a reminder, upcoming payment, statement, shipping notice,
  survey, refund, or cancellation.

Each email message is attached to at most one transaction, including across
runs (`used_messages` in `state.json`). Matching first finds as many one-to-one
pairs as possible, then improves their scores, and does not depend on input order.
Transactions that already had a receipt or were uploaded earlier are skipped.
`--finalize-missing` marks the rest as `no_receipt_found`; it only writes state
together with `--yes`, and it never marks a transaction that matched in this run
but was not uploaded (for example because of `--limit` or an upload error).

Before rendering, scripts, frames, embedded objects, meta refresh tags, and
inline event handlers are removed from the email HTML. Rendering also runs with
JavaScript disabled, remote loads blocked by a content security policy, and DNS
lookups blocked.

Uploads only happen with `--yes`. After each upload the script checks that the
CLI reports the receipt is attached before recording it in state.
