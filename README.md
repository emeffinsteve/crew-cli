# crew-cli

**crew-cli** is an unofficial command-line client for [Crew](https://www.trycrew.com). The command is `crew`. It is built for people and for AI agents that help look after day-to-day money.

API docs: [https://emeffinsteve.github.io/crew-cli/](https://emeffinsteve.github.io/crew-cli/)

Install on macOS or Linux:

```bash
curl -LsSf https://emeffinsteve.github.io/crew-cli/install.sh | sh
```

[![The unofficial Crew API docs portal](docs/assets/docs-portal-home.png)](https://emeffinsteve.github.io/crew-cli/)

## Why I made this

I wanted AI agents to help me review and manage my money, but in a pretty hands-on way. Most of the time that means asking an agent to:

- track down an expense and figure out what it was
- make sure a charge is categorized right and came out of the right pocket or bill
- get the receipt attached to the transaction
- fix things when I let one pocket go negative while other pockets have more money than they need

Doing that by clicking around the app gets old fast. A command-line tool is easier for me, and much easier for an agent, because every answer comes back as plain text or JSON and every change can be previewed before it happens. So I built this, and I keep it updated.

## What it looks like

The screenshot below uses made-up example data. Reads print tables. A write prints what it would do and does not make the change until you add `--yes`.

![Terminal showing crew pockets list, crew transactions list with the RECEIPT column, and a transfer dry run followed by the same command with --yes](docs/assets/cli-terminal.png)

The [docs portal](https://emeffinsteve.github.io/crew-cli/) has one page per API operation, guides, and notes on which calls Crew publishes and which came from the Crew web app.

![The docs portal API reference, with one page per operation](docs/assets/docs-portal-reference.png)

## How it works

`crew` talks to Crew's GraphQL API at `https://api.trycrew.com/willow/graphql`. Reads are the default. Anything that changes your account is a dry run first: it prints the operation and the variables, and does not make the change, until you run the same command with `--yes`.

```bash
crew transfers create --from Checking --to Groceries --amount 25.00        # dry run, no change made
crew transfers create --from Checking --to Groceries --amount 25.00 --yes  # does it
```

Names in examples (`Checking`, `Groceries`, `$25.00`) are placeholders. Pass a pocket or bill name, or an id from `--json` output. Prefix an id with `id:` to force id matching.

### Read-only commands

| Command | What it shows |
|---|---|
| `crew pockets list` | Accounts, pockets, and balances |
| `crew transactions list` | Activity, with the pocket, the bill, and a `RECEIPT` column |
| `crew transactions show <txn-id>` | One transaction and whether it has a receipt |
| `crew bills list` | Autopilot bills, amounts, and due dates |
| `crew cards list` | Cards, their status, and the pocket each virtual card uses |
| `crew autopilot status` | Autopilot reserve, funding, and shortfall |
| `crew plan list` | Pocket plan allocations |
| `crew income list` | Income and paycheck funding plans |
| `crew transfers destinations` | Places a transfer can go |

### Write commands

Each of these is a dry run unless you pass `--yes`.

| Command | What `--yes` does |
|---|---|
| `crew transfers create` | Moves money from one pocket or account to another |
| `crew pockets set` | Moves whatever closes the gap between a pocket's balance and `--to` |
| `crew bills create` / `update` / `delete` | Creates, edits, or archives a bill |
| `crew bills attach-card` | Attaches a card to a bill |
| `crew bills pay-extra` / `pay-occurrence` / `unassign` | Links or unlinks a transaction and a bill |
| `crew cards update` | Moves a virtual card to another pocket |
| `crew cards cancel` | Cancels a card (permanent) |
| `crew plan set` / `create` / `delete` | Edits the pocket plan |
| `crew transactions upload-receipt` | Attaches a JPEG, PNG, or PDF receipt to a transaction |
| `crew transactions delete-receipt` | Removes the receipt from a transaction |

`--dry-run` means the same thing as leaving off `--yes`. You cannot pass both.

### Examples

Six small toolkits built on the CLI live in [`examples/`](examples/). They are plain Python 3.11+ with no extra dependencies, and anything that writes to Crew is a dry run until `--yes`.

| Example | What it does |
|---|---|
| [receipt-sync](examples/receipt-sync/) | Matches email receipts to transactions and attaches them with `transactions upload-receipt` |
| [bill-card-audit](examples/bill-card-audit/) | Read-only check for bill cards on the wrong pocket, match rules wiped by attaching a card, and stale virtual cards |
| [bill-matcher](examples/bill-matcher/) | Finds recent charges that look like bill payments and prints a linking plan |
| [spending-export](examples/spending-export/) | Exports real outside spending to CSV, and warns when pocket balances overstate real cash |
| [bill-cleanup](examples/bill-cleanup/) | Finds active bills with no recent charges and prints an archive plan |
| [schema-drift](examples/schema-drift/) | Compares Crew's published GraphQL docs with a saved snapshot and checks the CLI's queries still fit |

## Install

The install script sets up [uv](https://docs.astral.sh/uv/) if you do not have it, then installs `crew`. uv downloads Python, so you do not need to install Python first. Running the script again upgrades.

macOS and Linux:

```bash
curl -LsSf https://emeffinsteve.github.io/crew-cli/install.sh | sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://emeffinsteve.github.io/crew-cli/install.ps1 | iex"
```

You can read the scripts first: [install.sh](install.sh), [install.ps1](install.ps1). If your terminal cannot find `crew`, open a new one.

Other ways, with Python 3.11 or newer. There is no PyPI release yet.

```bash
pipx install git+https://github.com/emeffinsteve/crew-cli.git
uv tool install git+https://github.com/emeffinsteve/crew-cli.git
```

From source:

```bash
git clone https://github.com/emeffinsteve/crew-cli.git
cd crew-cli
pip install -e .
```

Then check it:

```bash
crew --version
crew --help
```

## Log in

`crew login` walks through Crew's login: a code by text, then a code by email. On a terminal it asks for anything you leave out, and codes are hidden while you type.

```bash
crew login
```

Without a terminal, pass flags:

```bash
crew login --phone +15551234567 --sms-code 123456 --email you@example.com --email-code 654321
```

If the text code has not arrived yet, the command sends it and exits 2 with the next command to run. That next command continues the login. It does not send the code again.

The same steps are available one at a time:

```bash
crew auth sms-send --phone +15551234567
crew auth sms-verify --code 123456
crew auth email-send --email you@example.com
crew auth email-verify --code 654321
crew auth status
crew auth status --check
```

If you are already signed in at the Crew web app, you can import that session token instead:

```bash
crew auth token-import --stdin
```

Do not put the token on the command line, because it would end up in your shell history.

The session is stored only on your computer, in `~/.crew-api` (or `$CREW_HOME`). The folder is mode `0700` and the files are mode `0600`. `crew auth status` shows a short fingerprint of the token, never the token itself.

To log out, which deletes the local session files:

```bash
crew auth logout
```

Logout does not revoke the session on Crew's side.

## Using it with AI agents

- `crew --help` and `crew <command> --help` list every command, flag, and example.
- `--json` works on any command. Amounts in JSON are integer cents. Flags take dollars.
- Exit codes are stable: `0` ok, `1` network or API error, `2` usage, `3` login required, `4` refused by a safeguard. With `--json`, CLI errors go to stderr as `{"ok": false, "error": {"code": "...", "message": "...", "hint": "..."}}`. Argument mistakes from the command parser stay plain text.
- Writes are dry runs by default, so an agent can show you the plan before anything moves.
- [AGENTS.md](AGENTS.md) has the operating rules, and [`skills/`](skills/) has task guides.
- The docs portal publishes [llms.txt](https://emeffinsteve.github.io/crew-cli/llms.txt) so an agent can find its way around the API docs.

## How we keep it safe

This is a money tool, so the defaults lean careful, for me and for anyone else who uses it.

- **Dry run by default.** Every write shows what it would do and does not make the change until `--yes`. Transfers have no undo on Crew's side, so the CLI also refuses to repeat an identical transfer within 10 minutes unless you pass `--force`.
- **Local session, no telemetry.** The login token stays in `~/.crew-api` on your computer. The CLI does not collect analytics, and it only talks to Crew's own API.
- **Privacy and secret scans.** [`scripts/privacy_sweep.py`](scripts/privacy_sweep.py) fails if the repo contains tokens, emails, phone numbers, account numbers, or local file paths, and it can check against a private denylist. `gitleaks` scans the git history for secrets.
- **Tests and review.** The test suite runs on Python 3.11, 3.12, and 3.13, and mocks the network so tests never touch a real account. Changes get a code review from a second AI model, scoped to what changed, before they merge.
- **Watching for API changes.** Crew does not publish an API changelog. I check Crew's published docs every week for changes, and the [schema-drift example](examples/schema-drift/) lets you or a fork run the same kind of check.

## Command map

```
crew login
crew auth          sms-send, sms-verify, email-send, email-verify, status, logout, token-import
crew pockets       list, set
crew bills         list, pay-extra, pay-occurrence, unassign, create, attach-card, update, delete
crew cards         list, update, cancel
crew plan          list, set, create, delete
crew income        list
crew autopilot     status
crew transactions  list, show, upload-receipt, delete-receipt
crew transfers     destinations, create
```

The full reference is [docs/commands.md](docs/commands.md). Which calls Crew documents, which were found in the web app, and which this project has run is in [docs/api-operations.md](docs/api-operations.md) and on the [docs portal](https://emeffinsteve.github.io/crew-cli/).

## Development

```bash
python -m unittest discover -s tests -v
```

Tests mock HTTP. They do not log in and they do not contain a real account. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Disclaimer

- This is an unofficial tool built by a fan of Crew. It is not affiliated with, endorsed by, or supported by Crew or Bangor Savings Bank. "Crew" is their trademark.
- Crew's API is not an official public API yet, and it can change without notice. Several commands use operations that are not in Crew's published docs and were found by looking at how the Crew web app works. Those are tagged in the docs.
- This is shared for educational and personal-automation purposes, as is. **Use it at your own risk.** I am not responsible for anything that happens to your accounts or your money because of how you use this CLI.
- I plan to keep updating it weekly with AI agents that follow strict instructions.
- Issues and pull requests are welcome. I will review and consider them, but there is no guarantee that an issue gets fixed or a pull request gets accepted.

## License

The license is source-available. It is not open source. You may use, copy, modify, and fork it for personal, non-commercial use. You may not sell it or bundle it inside another product without written permission. Details are in [LICENSE](LICENSE). There is no warranty.

Requires Python 3.11 or newer. No third-party runtime dependencies.
