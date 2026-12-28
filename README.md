# crew

Unofficial command-line client for the [Crew](https://www.trycrew.com) banking API. Maintained by Steve Taylor, for people and for coding agents, until Crew ships an official client that does the same jobs.

Docs: [https://emeffinsteve.github.io/crew-cli/](https://emeffinsteve.github.io/crew-cli/). The portal is unofficial, same as this CLI. It is not Crew's documentation.

**This project is not affiliated with, endorsed by, or sponsored by Crew or Bangor Savings Bank.** "Crew" is their trademark. The API is theirs. This tool is a separate client that talks to the published individual endpoint and to a few operations the Crew web app already calls.

**The license is source-available. It is not open source.** You may use, copy, modify, and fork it for personal, non-commercial use. You may not sell it or bundle it inside another product without written permission. Crew (the company) has an additional permission to adopt the project. Details are in [LICENSE](LICENSE). There is no warranty. You use it at your own risk, on your own account.

GraphQL endpoint: `POST https://api.trycrew.com/willow/graphql`  
Login: `https://api.trycrew.com/willow/auth` (SMS code, then email code)

## Install

One command. It installs [uv](https://docs.astral.sh/uv/) if you do not have it, then installs `crew`. uv downloads Python. You do not install Python first.

macOS and Linux:

```bash
curl -LsSf https://emeffinsteve.github.io/crew-cli/install.sh | sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://emeffinsteve.github.io/crew-cli/install.ps1 | iex"
```

Read the script before you run it: [install.sh](install.sh), [install.ps1](install.ps1). A second run upgrades. If this terminal cannot find `crew`, open a new one.

```bash
crew --help
```

### Other ways

Python 3.11 or newer if you skip the script. No third-party runtime dependencies. There is no PyPI release yet. The package name would be `crew-cli`. The command is `crew`. The import package is `crewcli`.

```bash
pipx install git+https://github.com/emeffinsteve/crew-cli.git
```

```bash
uv tool install git+https://github.com/emeffinsteve/crew-cli.git
```

The commands above track `main`. To pin a tagged release, add its tag from [Releases](https://github.com/emeffinsteve/crew-cli/releases):

```bash
pipx install git+https://github.com/emeffinsteve/crew-cli.git@v0.3.0
```

From source:

```bash
git clone https://github.com/emeffinsteve/crew-cli.git
cd crew-cli
pip install -e .
python -m unittest discover -s tests -v
```

Or download a ZIP of `main`: <https://github.com/emeffinsteve/crew-cli/archive/refs/heads/main.zip>

```bash
crew --version
crew --help
```

## Log in

`crew login` runs the SMS code and then the email code. On a terminal it prompts for anything you leave out (codes are not echoed). Without a terminal, pass flags. If the SMS code has not arrived yet, the command sends the text and exits 2 with the next command. Run that next command to continue. It does not send the same code again. Already logged in is a no-op.

```bash
crew login
crew login --phone +15551234567 --sms-code 123456 --email you@example.com --email-code 654321
```

The same steps are also separate commands, for when you want one step at a time:

```bash
crew auth sms-send --phone +15551234567
crew auth sms-verify --code 123456
crew auth email-send --email you@example.com
crew auth email-verify --code 654321
crew auth status
crew auth status --check          # one live read, to see if the token works
```

`CREW_PHONE` and `CREW_EMAIL` are accepted in place of `--phone` and `--email`. A config file at `~/.crew-api/config.json` can hold `{"phone": "+15551234567", "email": "you@example.com"}`.

If you are already signed in at https://app.trycrew.com, you can import the bearer token from the browser instead of starting OTP:

```bash
crew auth token-import --stdin          # or: --file /path/to/token.txt
```

Do not put the token on the command line. It would land in shell history.

Crew rotates the token on responses. The CLI saves the new `Authorization` header after every response, before it looks at the body. A 401 marks the session unusable and the next command tells you to log in again. There is no documented refresh call and no documented lifetime.

`crew auth logout` deletes the local session files. It does not revoke the session on Crew's side.

## Five-minute quickstart

```bash
crew auth status
crew pockets list
crew bills list
crew bills list --due-within 14
crew cards list
crew autopilot status
crew plan list
crew transactions list --limit 10
crew transfers destinations
```

Add `--json` on any of those when a script or an agent needs to parse the result.

A write prints the operation and the variables, and sends nothing, until you repeat it with `--yes`:

```bash
crew transfers create --from Checking --to Groceries --amount 123.45
crew transfers create --from Checking --to Groceries --amount 123.45 --yes
```

Names in examples (`Groceries`, `Electric Co`, `Checking`, `$123.45`) are placeholders. Yours will differ. Pass a name or the id from `--json` output. Prefix an id with `id:` if you want to force id matching.

## Safety model

Reads are the default. They do not move money.

These commands are writes. Each one is a dry run unless you pass `--yes`:

| Command | What `--yes` does |
|---|---|
| `pockets set` | Transfers whatever closes the gap between a pocket's cleared balance and `--to` |
| `transfers create` | Moves an amount from one pocket or account to another |
| `bills pay-extra` | Attaches a transaction as an extra bill payment (does not consume the scheduled occurrence) |
| `bills pay-occurrence` | Attaches a transaction to one scheduled occurrence |
| `bills unassign` | Detaches a transaction from its bill |
| `bills create` | Creates a bill (`createBill`): name, amount, schedule, optional match rule. Refuses a duplicate exact name |
| `bills attach-card` | Attaches a card to a bill (`attachVirtualDebitCardToBill`). Card by last 4 digits or name |
| `bills update` | Edits amount, name, schedule, or match rule |
| `bills delete` | Archives a bill (`deleteBill`). Exact name or id. Not reversible from this CLI |
| `cards update` | Moves a virtual card to another pocket (`updateVirtualDebitCard`, sends only the card and pocket ids) |
| `cards cancel` | Cancels a card (`cancelDebitCard`). Permanent. Refused while a bill is attached unless `--force` |
| `plan set` | Updates a pocket-plan allocation |
| `plan create` | Creates one, if that pocket does not already have one |
| `plan delete` | Deletes one. Needs `--yes` and `--confirm-name` |

`--dry-run` is the same as omitting `--yes`. You cannot pass both.

Other guards:

- Transfers have no idempotency key on Crew's side. The CLI refuses an identical from/to/amount again within 10 minutes unless you pass `--force`. It records the attempt *before* the request, so a timeout still blocks a blind retry. Check `crew transactions list --limit 10` before you retry.
- `pockets set` does nothing if the pocket is already at the target. It warns when the source pocket looks short.
- `bills pay-extra` and `bills pay-occurrence` do nothing if the transaction is already on that bill, and they refuse (exit 4) if it is on a different bill. Unassign first.
- `plan create` refuses when an allocation already exists. Use `plan set`.
- `plan set` and `bills update` merge your flags into the current record, so fields you omit are kept.
- The "not enough for your bills" line from `autopilot status` is a heuristic (projected shortfall, or a negative funding or checking pocket). Crew does not expose the exact banner rule.
- Redirects are not followed. The User-Agent is `crew-cli/<version> (unofficial)`.

Exit codes: `0` ok, `1` network or API error, `2` usage, `3` login required, `4` refused by a safeguard. Errors name a next command. `--json` errors go to stderr as `{"ok": false, "error": {"code", "message", "hint"}}`.

## Where state lives

`$CREW_HOME` or `~/.crew-api`. The directory is mode `0700`. `session.json`, `pending.json`, `transfers.json`, and `config.json` are mode `0600`. Writes are atomic. Tokens are not printed. `crew auth status` shows an 8-character fingerprint of the token, not the token.

Do not commit that directory. Do not paste a token or an OTP into an issue. See [SECURITY.md](SECURITY.md).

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
crew transactions  list
crew transfers     destinations, create
```

Every resource and every verb has `--help` with examples. The longer reference is [docs/commands.md](docs/commands.md). Which API calls are documented by Crew, which were found in the web app, and which this project has actually run, is [docs/api-operations.md](docs/api-operations.md). The same material, with one page per operation, is the [docs portal](https://emeffinsteve.github.io/crew-cli/).

## For agents

[AGENTS.md](AGENTS.md) is the operating guide: read before you write, dry-run first, and the money-movement rules. Task skills live in [`skills/`](skills/). A reusable agent definition is [agents/crew-assistant.md](agents/crew-assistant.md) (and [.cursor/agents/crew-assistant.md](.cursor/agents/crew-assistant.md)). [llms.txt](llms.txt) is a short map of those files.

## What this version does not do

- Undelete a bill (`undeleteBill` exists in Crew's API and is not wired in).
- Create, edit, or delete income / paycheck funding plans. Income is read-only.
- Order, create, freeze, or unfreeze a card, or change a card's name, color or limit. Disputes, chat, or profile edits.
- An idempotency key for transfers. Crew does not provide one, and this CLI does not pretend otherwise.

Pocket-plan create and delete, bill update, and unassign are implemented. They were not the calls confirmed live when this client was first exercised. `updateAllocation` and `assignTransactionToBillPaymentByDate` were. Reads, `createBill`, `deleteBill`, transfers, extra bill payments, `attachVirtualDebitCardToBill`, `cancelDebitCard`, and `updateVirtualDebitCard` were used. The breakdown is in the API reference.

## Development

```bash
python -m unittest discover -s tests -v
```

Tests mock HTTP. They do not log in and they do not contain a real account. See [CONTRIBUTING.md](CONTRIBUTING.md).

Example toolkits built on the CLI, including receipt sync, bill and card audits, bill matching, spending export, stale bill cleanup, and a schema drift checker, are in [examples/](examples/).
