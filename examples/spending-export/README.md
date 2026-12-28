# Spending export (example)

Exports real external spending from Crew Checking and summarizes it by
merchant and category. Read-only.

Kept: debits that left the account, such as card, ACH and check payments.
Dropped: internal pocket transfers (`SUBACCOUNT`), book transfers,
allowances, credit earmarks, interest, deposits, refunds and other credits.

## Requirements

- Python 3.11+
- The `crew` CLI, logged in

The `crew` binary is found on `PATH`; override it with `--crew-bin`.

## Run

```bash
cd examples/spending-export

# Last 90 days, summary on screen
python3 export_spending.py

# Also write a per-transaction CSV
python3 export_spending.py --days 30 --csv spending.csv

# JSON (amounts in cents)
python3 export_spending.py --json

# Offline, from saved output
python3 export_spending.py --input-transactions txns.json --input-pockets pockets.json
```

CSV columns: `date, amount, merchant, category, type, pocket, status, transaction_id`.
Crew's transaction list does not include a spending category, so `category`
falls back to the transaction type (`CARD`, `ACH`) unless a category field
is present.

## Negative primary pocket check

Pocket balances can add up to more than the cash in the account when one
pocket, often the primary Checking pocket, is negative. The negative pocket
is money the other pockets are "owed", so adding up the positive pockets
overstates what you can spend.

The script compares the account's real balance with the sum of its positive
pockets. When the positive pockets are larger, it prints a warning with the
difference and lists the negative pockets.
