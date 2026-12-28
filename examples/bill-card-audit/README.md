# Bill and card audit (example)

Read-only check of your Crew bills and virtual cards. It flags:

| Check | Meaning |
|---|---|
| `card_not_on_reserve` | A card linked to a bill is pinned to a pocket that is not the bill reserve (for example Spending, or the main pocket). |
| `rule_wiped` | An active bill has a card attached, but its match rule is missing `match`, `minAmount` or `maxAmount`. Attaching a card to a bill can wipe these, so re-apply them with `crew bills update`. |
| `rule_unknown` | The match rule fields were not in the bill data, so the rule could not be checked. |
| `no_card_or_rule` | An active bill has neither a linked card nor match text, so charges will not be matched to it automatically. |
| `stale_card` | An active virtual card had no charges in the last `--stale-days` days (default 60). |

## Requirements

- Python 3.11+
- The `crew` CLI, logged in

The `crew` binary is found on `PATH`; override it with `--crew-bin`.

## Run

```bash
cd examples/bill-card-audit

# Live, read-only
python3 audit.py
python3 audit.py --stale-days 90 --json

# Offline, from saved output
crew bills list --json > bills.json
crew cards list --all --json > cards.json
crew pockets list --all --json > pockets.json
crew transactions list --since 60d --limit 3000 --json > txns.json
python3 audit.py --input-bills bills.json --input-cards cards.json \
  --input-pockets pockets.json --input-transactions txns.json
```

## Where the match rule comes from

`crew bills list --json` shows which card is attached to a bill, but not the
rule's `match`, `minAmount` or `maxAmount`. For live runs the script reads
them with a dry run of `crew bills update --bill <id> --match __probe__`,
which reports the current rule and sends no change. It never passes `--yes`.
Turn this off with `--no-probe-rules`. With `--input-bills`, include
`match`, `minAmount` and `maxAmount` in each bill's `rule` if you have
them; otherwise those bills show as `rule_unknown`.

A pocket counts as the bill reserve when its type is `BILL_RESERVE`. If
pocket types are not available, the pocket name is compared with
`--reserve-pocket` (default `Autopilot Reserve`).

This script never writes to Crew.
