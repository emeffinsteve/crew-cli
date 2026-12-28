# Examples

Small toolkits built on the `crew` CLI. Each one is plain Python 3.11+ with
no dependencies beyond the standard library. The Crew examples read live data
with `crew ... --json` and can also read saved JSON with `--input-*` flags.
The schema drift checker reads the published Crew docs instead.
Anything that writes to Crew is a dry run until you pass `--yes`.

| Example | What it does |
|---|---|
| [receipt-sync](receipt-sync/) | Matches email receipts to transactions and attaches them with `transactions upload-receipt`. |
| [bill-card-audit](bill-card-audit/) | Read-only check of bills and virtual cards: bill cards off the reserve pocket, match rules wiped by attaching a card, bills with no card or rule, and stale virtual cards. |
| [bill-matcher](bill-matcher/) | Finds recent debits that look like bill payments and prints a linking plan (`bills pay-occurrence`), linked only with `--yes`. |
| [spending-export](spending-export/) | Exports real external spending to CSV with merchant and category summaries, and warns when pocket balances overstate real cash. |
| [bill-cleanup](bill-cleanup/) | Finds active bills with no recent charges or on canceled or frozen cards, and prints an archive plan (`bills delete`), archived only with `--yes`. |
| [schema-drift](schema-drift/) | Compares the published Crew GraphQL docs with a saved snapshot and checks that the CLI's queries still fit the docs. |

The examples hold no account data. Saved inputs and outputs stay in local
files that you choose.
