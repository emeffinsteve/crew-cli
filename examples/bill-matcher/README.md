# Bill matcher (example)

Finds recent Checking debits that look like bill payments but are not linked
to a bill, and proposes which bill each one pays.

A debit matches a bill when all of these hold:

- the merchant text matches the bill's match rule or bill name,
- the amount fits the bill's rule min and max (when both are set) or is
  within `--amount-tolerance-pct` / `--amount-tolerance` of the bill amount,
- the debit is within `--date-window` days of one of the bill's due dates.

Internal pocket transfers, book transfers, allowances, credits and deposits
are ignored. Each bill gets at most one debit. When two bills fit about
equally well, the debit is listed as ambiguous for you to review and is never
linked automatically.

## Requirements

- Python 3.11+
- The `crew` CLI, logged in

The `crew` binary is found on `PATH`; override it with `--crew-bin`.

## Run

```bash
cd examples/bill-matcher

# Dry run (default): prints the linking plan
python3 match_bills.py
python3 match_bills.py --days 30 --json

# Link the planned matches with crew bills pay-occurrence
python3 match_bills.py --yes

# Offline, from saved output. Add "bill": null or "bill": {"id": ...}
# to each saved transaction so linked ones can be skipped.
python3 match_bills.py --input-bills bills.json --input-transactions txns.json
```

Each planned link is shown as the command that would run:

```bash
crew bills pay-occurrence --bill id:<bill-id> --transaction <txn-id> --date 2026-01-15 --yes
```

The occurrence date is the bill's overdue date if it has one, otherwise its
next due date.

## Linked transactions and match rules

`crew transactions list --json` does not say whether a transaction is on a
bill, so live runs read each debit with `crew transactions show` (read-only).
`crew bills list --json` does not include rule `match`, `minAmount` or
`maxAmount`, so live runs read them with a dry run of `crew bills update`
that sends no change (`--no-probe-rules` turns this off).

Links are only sent when you pass `--yes`.
