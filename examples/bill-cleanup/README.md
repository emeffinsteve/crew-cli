# Stale bill finder (example)

Finds active Crew bills that may be stale or canceled so you can review them.

| Reason | Meaning |
|---|---|
| `no_charges` | No debit in the last `--days` days (default 90) was linked to the bill, charged on the bill's card, or matched its merchant and amount. |
| `card_canceled` | The card attached to the bill is deactivated or deactivating. |
| `card_frozen` | The card attached to the bill is frozen. |
| `infrequent_schedule` | The bill repeats less often than `--days` (a yearly bill, for example), so no charge in the window is expected. |

The archive plan includes bills with `no_charges` or `card_canceled`, except
those marked `infrequent_schedule`. Bills flagged only `card_frozen` are
listed but never archived automatically.

## Requirements

- Python 3.11+
- The `crew` CLI, logged in

The `crew` binary is found on `PATH`; override it with `--crew-bin`.
Cards are read with `crew cards list --all` so canceled cards are included.

## Run

```bash
cd examples/bill-cleanup

# Dry run (default): prints flagged bills and the archive plan
python3 find_stale_bills.py
python3 find_stale_bills.py --days 120 --json

# Archive the bills in the plan (crew bills delete)
python3 find_stale_bills.py --yes

# Offline, from saved output
python3 find_stale_bills.py --input-bills bills.json --input-cards cards.json \
  --input-transactions txns.json
```

Each planned archive is shown as the command that would run:

```bash
crew bills delete --bill id:<bill-id> --yes
```

Live runs read bill links with `crew transactions show` and match rules with
a dry run of `crew bills update` that sends no change. Turn these off with
`--no-links` and `--no-probe-rules`.

Review the plan before using `--yes`. A bill can be real even with no charge
in the window, for example a bill paid from another account.
