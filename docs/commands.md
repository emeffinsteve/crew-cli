# Command reference

The docs portal is [https://emeffinsteve.github.io/crew-cli/](https://emeffinsteve.github.io/crew-cli/). This file is the command list.

`crew <resource> <verb> [flags]`. Discover one level at a time: `crew --help`, then `crew pockets --help`, then `crew pockets set --help`. Every `--help` has examples.

Global flags:

| Flag | Where | Meaning |
|---|---|---|
| `--json` | before the resource, or on the verb | Machine-readable JSON on stdout. Errors are JSON on stderr |
| `--verbose` | same | One line per request on stderr. Never prints the token |
| `--version` | `crew --version` | Prints `crew <version>` |
| `--yes` | write verbs | Send the mutation. Without it, nothing is sent |
| `--dry-run` | write verbs | Same as the default. Mutually exclusive with `--yes` |

Flags must be written in full: `--y` is an error, not `--yes`. This keeps a typo from sending a write.

`--json` on the resource itself (`crew pockets --json list`) is not accepted. Use `crew pockets list --json` or `crew --json pockets list`.

Exit codes: `0` ok, `1` network or API error, `2` usage, `3` not logged in or session rejected, `4` refused by a safeguard (duplicate transfer, transaction already on another bill, plan already exists, confirm-name mismatch is usage/2; also a card that still has a bill, is not activated, or is deactivated for `cards update`, and a physical card for `bills attach-card`).

Amounts on the CLI are dollars: `200`, `123.45`, `$123.45`. The API uses cents. Zero is rejected except where a target balance of zero is meaningful (`pockets set --to 0`).

Names: `--pocket`, `--bill`, `--from`, and `--to` take a name or an id. Cards (`cards cancel`, `cards update`, `bills attach-card`) take the last 4 digits, a name, or an id. Exact name wins, then a unique substring. An ambiguous name lists the candidates and exits 2. A value that looks like a Relay id is treated as an id. Prefix `id:` to force that. Older write dry-runs that are given ids do not need the network. The card verbs (`cards cancel`, `cards update`, `bills attach-card`) always read your cards (and bills) first, even in a dry run.

Environment:

| Variable | Effect |
|---|---|
| `CREW_HOME` | Session directory. Default `~/.crew-api` |
| `CREW_PHONE` | Default for `auth sms-send` |
| `CREW_EMAIL` | Default for `auth email-send` |
| `CREW_TZ` | Time zone for `--since` day boundaries. Default is the system local zone, or UTC when that cannot be determined |

## login

Log in with SMS, then email, in one command. On a terminal, omitted values are prompted and codes are hidden. Without a terminal, pass flags. A missing code after a send exits 2 and names the next `crew login` command. That follow-up continues; it does not send the same code again. Already logged in is a no-op.

| Flag | Required | Meaning |
|---|---|---|
| `--phone` | to start | E.164, US/Canada. Falls back to `CREW_PHONE`, then `config.json` |
| `--sms-code` | after the text is sent | SMS code |
| `--email` | when Crew only returns a masked address | Full account email. Falls back to `CREW_EMAIL` |
| `--email-code` | after the email is sent | Email code |

A single-factor account finishes after `--sms-code`.

```bash
crew login
crew login --phone +15551234567 --sms-code 123456 --email you@example.com --email-code 654321
crew login --sms-code 123456
crew login --email you@example.com --email-code 654321
```

Not logged in, every other command exits 3 and says `not logged in: run crew login`.

## auth

The same login, one step per command. Use these when you want to drive each call yourself. `crew login` is the usual path.

### auth sms-send

Text a login code. Optional `--phone` (E.164, US/Canada). Falls back to `CREW_PHONE`, then `config.json`.

```bash
crew auth sms-send --phone +15551234567
CREW_PHONE=+15551234567 crew auth sms-send
```

The phone is not printed back in full. Next: `crew auth sms-verify --code <sms-code>`.

### auth sms-verify

Required `--code`. If SMS was already verified, this is a no-op and prints the next step.

```bash
crew auth sms-verify --code 123456
```

### auth email-send

After SMS, when the account is not single-factor. Optional `--email`. If Crew only returned a masked address, `--email` is required.

```bash
crew auth email-send
crew auth email-send --email you@example.com
```

### auth email-verify

Required `--code`. Completes login. If you are already logged in and nothing is pending, this is a no-op.

```bash
crew auth email-verify --code 654321
```

### auth status

Show the stage and the next command. No network unless `--check`.

```bash
crew auth status
crew auth status --check --json
```

Not logged in exits other commands with code 3 and `not logged in: run crew login`.

### auth logout

Delete local `session.json` and `pending.json`. Does not revoke the upstream session. Safe to run twice.

```bash
crew auth logout
```

### auth token-import

Load a bearer token from stdin or a file. Refuses a token passed any other way.

```bash
pbpaste | crew auth token-import --stdin
crew auth token-import --file /tmp/token.txt
```

## pockets

### pockets list

Cleared balance per pocket. BILL pockets are hidden unless `--all` or `--type BILL`.

| Flag | Required | Meaning |
|---|---|---|
| `--type` | no | Comma list: `SPENDING`, `SAVINGS`, `BILL`, `BILL_RESERVE`, `CREDIT`, `CREDIT_RESERVE` |
| `--name` | no | Substring filter |
| `--all` | no | Include BILL pockets |

```bash
crew pockets list
crew pockets list --type SAVINGS --json
crew pockets list --name groceries
crew pockets list --all
```

### pockets set

Move money so `--pocket` lands on `--to`. Positive gap comes out of `--from`. Negative gap goes back to `--from`. Dry run by default. Already-at-target is a no-op and sends nothing.

| Flag | Required | Meaning |
|---|---|---|
| `--pocket` | yes | Pocket name or id |
| `--to` | yes | Target balance in dollars. Zero allowed |
| `--from` | yes | Source or sink. Must differ from `--pocket` |
| `--memo` | no | Transfer memo |
| `--force` | no | Allow a repeat of the same transfer within 10 minutes |
| `--yes` | no | Execute |

```bash
crew pockets set --pocket Groceries --to 200 --from Checking
crew pockets set --pocket Groceries --to 200 --from Checking --yes
crew pockets set --pocket Groceries --to 0 --from 'Autopilot Funding'
```

## bills

### bills list

Activated bills, soonest due first. Overdue bills sort first.

| Flag | Required | Meaning |
|---|---|---|
| `--name` | no | Substring filter |
| `--due-within` | no | Days. Includes overdue |
| `--overdue` | no | Only overdue |
| `--all` | no | Include deactivated bills |

```bash
crew bills list
crew bills list --due-within 14
crew bills list --overdue --json
```

### bills pay-extra

Attach a transaction as an extra payment (`createUnscheduledBillPayment`). Does not mark a scheduled occurrence paid. Dry run by default. With `--yes`, already-on-this-bill is a no-op; on another bill exits 4.

| Flag | Required | Meaning |
|---|---|---|
| `--bill` | yes | Name or id |
| `--transaction` | yes | Cash transaction id from `transactions list` |
| `--skip-check` | no | Skip the "already assigned?" read |
| `--yes` | no | Execute |

```bash
crew bills pay-extra --bill 'Electric Co' --transaction <txn-id>
crew bills pay-extra --bill 'Electric Co' --transaction <txn-id> --yes
```

### bills pay-occurrence

Assign a transaction to one scheduled date (`assignTransactionToBillPaymentByDate`). This is the write that was verified live. Same already-assigned behavior as pay-extra.

| Flag | Required | Meaning |
|---|---|---|
| `--bill` | yes | Name or id |
| `--transaction` | yes | Cash transaction id |
| `--date` | yes | Occurrence date `YYYY-MM-DD` |
| `--skip-check` | no | Skip the pre-check |
| `--yes` | no | Execute |

```bash
crew bills pay-occurrence --bill 'Electric Co' --transaction <txn-id> --date 2026-12-15
crew bills pay-occurrence --bill 'Electric Co' --transaction <txn-id> --date 2026-12-15 --yes
```

### bills unassign

Detach a transaction. Dry run by default. With `--yes`, a transaction that has no bill is a no-op. Not confirmed live.

```bash
crew bills unassign --transaction <txn-id>
crew bills unassign --transaction <txn-id> --yes
```

### bills create

Create a bill (`createBill`). Dry run by default: it reads your account id and bill list (read-only calls), prints the exact `CreateBill` variables, and does not send the mutation. The output includes your account id and bill details, so redact it before you paste it into an issue. The bill is created on your spend account (read from `currentUser`; override with `--account`). A bill with the same exact name (case and apostrophe style ignored) on your spend account is refused with exit 4 unless you pass `--allow-duplicate`; with `--account` that check is skipped. Amounts above the 32-bit cents limit, a zero or negative interval, and an end date before the anchor date exit 2. No card, pocket, or funding is attached. Used live (December 2026).

| Flag | Required | Meaning |
|---|---|---|
| `--name` | yes | Bill name |
| `--amount` | yes | Dollars |
| `--anchor-date` | yes | `YYYY-MM-DD` first or next due date |
| `--frequency` | no | `daily`, `weekly`, `bimonthly`, `monthly` (default `monthly`) |
| `--interval` | no | Integer, default 1. A yearly bill is `--frequency monthly --interval 12` |
| `--match` | no | Match text for the transaction |
| `--min-amount`, `--max-amount` | no | Match range, dollars. Min above max exits 2 |
| `--end-date` | no | `YYYY-MM-DD` |
| `--auto-adjust` / `--no-auto-adjust` | no | Toggle |
| `--account` | no | Account id (default: your spend account) |
| `--allow-duplicate` | no | Allow a second bill with the same exact name |
| `--yes` | no | Execute |

```bash
crew bills create --name 'Streaming Plus' --amount 15.99 --anchor-date 2027-01-15
crew bills create --name 'Gym Annual' --amount 99.00 --anchor-date 2027-03-15 \
  --frequency monthly --interval 12 --match 'gym annual' --min-amount 90 --max-amount 110 --yes
```

With no match flags the rule is empty: no match text or range is set. Add one later with `bills update`.

### bills attach-card

Attach a card to a bill (`attachVirtualDebitCardToBill`). `crew bills attach-card <bill> <card>`. The bill is a name or id. The card is its last 4 digits, its name, or `id:<id>`; see `crew cards list`. Dry run by default: it reads your bills and cards (read-only calls), prints the exact variables (`billId`, `debitCardId`) and the bill's current card, and sends nothing. The bill already using that card is a no-op. A card that is not `ACTIVATED`, or a physical card, is refused with exit 4. Used live with virtual cards, debit and credit (December 2026).

```bash
crew bills attach-card 'Streaming Plus' 4242
crew bills attach-card 'Streaming Plus' 'Bills Card' --yes
```

### bills update

Edit amount, name, schedule, or the match rule. Omitted fields stay as they are. Match flags merge into the current rule. Min above max exits 2. Dry run by default. Not confirmed live.

| Flag | Required | Meaning |
|---|---|---|
| `--bill` | yes | Name or id |
| `--amount` | no | Dollars |
| `--rename` | no | New name |
| `--match` | no | Match text |
| `--min-amount`, `--max-amount` | no | Match range, dollars |
| `--anchor-date`, `--end-date` | no | `YYYY-MM-DD` |
| `--frequency` | no | `daily`, `weekly`, `bimonthly`, `monthly` |
| `--interval` | no | Integer |
| `--auto-adjust` / `--no-auto-adjust` | no | Toggle |
| `--yes` | no | Execute |

```bash
crew bills update --bill 'Electric Co' --amount 123.45
crew bills update --bill 'Internet Co' --max-amount 80.00 --yes
crew bills update --bill 'City Water' --match 'city water' --min-amount 30 --max-amount 35
```

Nothing-to-change exits 2 and prints an example.

### bills delete

Archive a bill (`deleteBill`). Exact name only (straight and curly apostrophes compare equal), or an id. A substring is not enough. Dry run by default. This was used live. `undeleteBill` is not a command here.

```bash
crew bills delete --bill 'Streaming Plus'
crew bills delete --bill 'Electric Co' --yes
```

## cards

Cards on your account: debit and credit, virtual and physical. A card is picked by its last 4 digits, its name (exact name wins, then a unique substring), or `id:<id>`. The pick looks at every card, deactivated ones included, so a deactivated card never silently resolves to a different active one. More than one match lists the candidates and exits 2; pass `id:<id>` then. The write verbs read your cards first (read-only calls), even in a dry run.

### cards list

Read-only. Name, last 4, status, type (`debit` or `credit`), form (`virtual`, `physical`, `single_use`), pocket, and attached bills. Deactivated and deactivating cards are hidden unless you pass `--all`. The pocket is the one a virtual card is pinned to; `-` means it spends from its account's main pocket.

| Flag | Required | Meaning |
|---|---|---|
| `--all` | no | Include deactivated and deactivating cards |

```bash
crew cards list
crew cards list --all --json
```

`--json` gives `count`, `hidden_inactive`, and `cards`: `id`, `name`, `last_four`, `status`, `frozen_status`, `type`, `form_factor`, `pocket`, `pocket_id`, `owner`, `owner_id`, `account_id`, `account`, `account_mask`, `monthly_limit`, `cancel_after`, `expires`, `note`, and `bills` (`id`, `name`). Crew does not return a card's creation date or last use, so this command cannot show them.

### cards cancel

Cancel a card (`cancelDebitCard`). `crew cards cancel <card>`. Permanent. Dry run by default. Refused with exit 4 while a bill is attached to the card, unless you pass `--force`; move the bill first with `bills attach-card`. The command checks that Crew's reply shows the card deactivating or deactivated. A card that is already deactivating or deactivated is a no-op. The card goes to `DEACTIVATING`, then `DEACTIVATED`. Used live (December 2026).

| Flag | Required | Meaning |
|---|---|---|
| `--force` | no | Cancel even though a bill is attached |
| `--yes` | no | Execute |

```bash
crew cards cancel 7777
crew cards cancel 'Old Gym Card' --yes
```

### cards update

Move a virtual card to another pocket (`updateVirtualDebitCard`). `crew cards update <card> --pocket <pocket>`. It sends only `debitCardId` and `subaccountId`, so the card's name, color, monthly limit, and cancel-after date are left alone. A physical card is refused with exit 2 and a deactivated one with exit 4. The pocket must be on your spend account (a pocket on another household member's account is refused with exit 2). A card already in that pocket is a no-op. The command checks that Crew's reply shows the new pocket. Dry run by default. Used live (December 2026).

| Flag | Required | Meaning |
|---|---|---|
| `--pocket` | yes | Pocket name or id (see `crew pockets list`) |
| `--yes` | no | Execute |

```bash
crew cards update 4242 --pocket Spending
crew cards update 'Streaming' --pocket Groceries --yes
```

## plan

Pocket-plan allocations (the monthly amount Autopilot aims at a pocket). Not the same as moving the current balance (`transfers` / `pockets set`).

### plan list

```bash
crew plan list
crew plan list --pocket Groceries --json
```

`--pocket` filters by pocket name or nickname. The per-contribution column prefers the API's number. If the API omits it, a weekly amount is `monthly * 84 * interval / 365.25` cents. $123.00 a month, weekly, is $28.29. The text marks derived numbers.

### plan set

Change an existing allocation. Unset fields are copied from the current one. Dry run by default. `updateAllocation` was verified live. Input fields: `allocationId`, `anchorDate`, `endDate`, `frequency`, `frequencyInterval`, `monthlyTargetAmount`, `doNotExceedTarget`, `nickname`.

| Flag | Required | Meaning |
|---|---|---|
| `--pocket` | yes | Pocket name, nickname, allocation id, or pocket id |
| `--monthly` | no | Monthly target, dollars |
| `--frequency` | no | `daily`, `weekly`, `bimonthly`, `monthly` |
| `--interval` | no | Keep current if omitted |
| `--anchor-date` | no | `YYYY-MM-DD` |
| `--end-date` | no | `YYYY-MM-DD` |
| `--nickname` | no | Label |
| `--do-not-exceed` / `--allow-exceed` | no | Cap |
| `--yes` | no | Execute |

```bash
crew plan set --pocket Groceries --monthly 123
crew plan set --pocket Groceries --monthly 123 --frequency weekly --yes
```

No allocation for that pocket exits 2 and points at `plan create`.

### plan create

For a pocket that has no allocation. Refuses (exit 4) if one exists. Dry run by default. Not confirmed live. Defaults: weekly, interval 1, do-not-exceed. `--anchor-date` is required.

```bash
crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15
crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15 --yes
```

### plan delete

Dry run by default. Execution needs `--yes` and `--confirm-name` equal to the pocket name (or its nickname). Not confirmed live.

```bash
crew plan delete --pocket Groceries
crew plan delete --pocket Groceries --confirm-name Groceries --yes
```

## income

### income list

Read-only paycheck / funding plans and yearly totals. There is no create, edit, or delete.

```bash
crew income list
crew income list --json
```

## autopilot

### autopilot status

Reserve total, funding pocket, next funding estimate, projected shortfall, and a derived "not enough for your bills" banner.

| Flag | Required | Meaning |
|---|---|---|
| `--plans` | no | Also list income plans and pocket-plan allocations |
| `--rows` | no | Projection rows to print. Default 5 |

```bash
crew autopilot status
crew autopilot status --plans --rows 10
crew autopilot status --json
```

A failed section is reported in `section_errors` and does not drop the sections that worked. Auth failures still stop the command.

## transactions

### transactions list

Newest first, on the spend account.

| Flag | Required | Meaning |
|---|---|---|
| `--since` | no | `YYYY-MM-DD`, or `30d` / `12w` / `3m`. Default `30d` |
| `--pocket` | no | Name or id |
| `--limit` | no | Default 50. Pages internally |

```bash
crew transactions list
crew transactions list --since 90d --limit 100 --json
crew transactions list --since 2026-11-01 --pocket Groceries
```

The list document asks for a `bill` on each row when the API returns one. `pay-extra` pre-checks with the activity detail query, which does select `bill`.

Each row also shows a `RECEIPT` column: `-` when no receipt is attached, `yes (pdf)` or `yes (image)` when one is.

### transactions show

Read-only. Shows one transaction and its receipt status: whether a receipt is attached, its file type, the receipt URL, and whether Crew allows uploading or deleting a receipt on it.

```bash
crew transactions show <txn-id>
crew transactions show <txn-id> --json
```

### transactions upload-receipt

Attaches a receipt file to a transaction. Dry run by default; pass `--yes` to upload.

| Argument | Required | Meaning |
|---|---|---|
| `transaction` | yes | Cash transaction id from `transactions list` |
| `file` | yes | Receipt file. JPEG, PNG or PDF (detected from the file contents). PDFs over 10 MB are refused |
| `--replace` | no | Overwrite a receipt that is already attached (otherwise refused, exit 4) |
| `--yes` | no | Execute |

```bash
crew transactions upload-receipt <txn-id> receipt.pdf
crew transactions upload-receipt <txn-id> receipt.png --yes
```

The file is sent the same way the Crew web app sends it: `multipart/form-data` with `query`, `variables` (the file position replaced by the path `input.receiptImage`), and a file part named `input.receiptImage`. After the upload the CLI re-reads the transaction and fails (exit 1) if `receiptImageUrl` is still empty. WebP, HEIC and other types are refused (exit 2); convert them to JPEG, PNG or PDF first.

To match email receipts to transactions in bulk, see the [receipt-sync example](../examples/receipt-sync/). Other example toolkits are listed in [examples/](../examples/).

### transactions delete-receipt

Removes the receipt from a transaction. Dry run by default; pass `--yes` to delete. A transaction with no receipt is a no-op.

```bash
crew transactions delete-receipt <txn-id>
crew transactions delete-receipt <txn-id> --yes
```

`upload-receipt` and `delete-receipt` use `uploadCashTransactionReceipt` and `deleteCashTransactionReceipt`. Both are reverse-engineered, undocumented web-app mutations: they were captured from the app.trycrew.com JavaScript bundle and are not in the published docs at docs.trycrew.com.


## transfers

### transfers destinations

Every pocket and account a transfer can name, with ids. `--name` is a substring filter. A failed extra section is reported; pockets from the main read still show.

```bash
crew transfers destinations
crew transfers destinations --name savings --json
```

### transfers create

Move a fixed amount. Dry run by default. `initiateTransfer` was used live. No idempotency key: the same from, to, and amount within 10 minutes exits 4 unless `--force`. A network error during `--yes` leaves the attempt logged, and the next identical command is refused until you have looked at recent transactions.

| Flag | Required | Meaning |
|---|---|---|
| `--from` | yes | Name or id |
| `--to` | yes | Name or id. Must differ |
| `--amount` | yes | Dollars, greater than zero |
| `--memo` | no | Memo |
| `--force` | no | Override the 10-minute duplicate guard |
| `--yes` | no | Execute |

```bash
crew transfers create --from Checking --to Groceries --amount 123.45
crew transfers create --from Checking --to Groceries --amount 123.45 --yes
crew transfers create --from 'Autopilot Funding' --to Groceries --amount 50 --memo 'top up'
```

## JSON shape

Success JSON is the same object the text view is built from, plus `dry_run` / `executed` / `noop` on writes. A dry-run includes `operation`, `summary`, `variables`, and `query`.

```bash
crew pockets list --json
crew transfers create --from Checking --to Groceries --amount 123.45 --json
```

Do not pipe a session file into anything except `auth token-import`.
