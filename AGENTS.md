# Agents using crew

This file is for an agent operating a Crew account with the `crew` command. It is also the rule set for an agent editing this repository.

`crew` is an unofficial client for the Crew API at `https://api.trycrew.com`. It is not Crew's product and not Bangor Savings Bank's product. The license in `LICENSE` is source-available, not open source. Personal, non-commercial use.

Read `crew --help`, then the verb's `--help`, before you invent flags. Do not load this whole manual into a guess. The command reference is `docs/commands.md`. Which calls have been run against the live API is `docs/api-operations.md`.

## Session

- State is `$CREW_HOME` or `~/.crew-api` (directory `0700`, files `0600`).
- Never print, log, commit, or paste `session.json`, a bearer token, or an OTP.
- Never pass a token as an argument. `crew auth token-import --stdin` or `--file` only.
- Start with `crew auth status`. It does not hit the network.
- Exit code 3 means not logged in. Stop and tell the person to run `crew login`. Do not ask them to paste a token or a one-time code into the chat.
- `crew login` prompts on a terminal. For a non-interactive run, pass `--phone`, `--sms-code`, `--email`, and `--email-code`. If a code is not known yet, the command exits 2 and prints the next `crew login` invocation. Run that. Do not repeat the earlier flags in a way that sends a second code; a follow-up call continues the saved step.
- The `crew auth` steps (`sms-send`, `sms-verify`, `email-send`, `email-verify`) are the same flow split apart. Prefer `crew login`.

## Read before you write

Default to reads. Run the read that answers the question, with `--json` when you need to parse it.

| Question | Command |
|---|---|
| Balances | `crew pockets list --json` |
| Bills due or overdue | `crew bills list --json`, `--due-within N`, `--overdue` |
| Shortfall / "not enough for bills" | `crew autopilot status --json` |
| Pocket plan (monthly targets) | `crew plan list --json` |
| Income plan | `crew income list --json` |
| Recent activity | `crew transactions list --limit 20 --json` |
| Where money can go | `crew transfers destinations --json` |

The autopilot banner is a heuristic. Say that when you relay it. Amounts in `--json` for balances and bill amounts are integer cents. Divide by 100 for dollars. Do not convert again on the CLI: flags take dollars.

Names and ids come from those reads. Do not invent an id. If a name is ambiguous, the CLI exits 2 and lists candidates. Pick from that list. Do not guess.

## Writes

Every write is a dry run until `--yes`. The first invocation must omit `--yes`.

1. Read the current state.
2. Run the write with no `--yes`.
3. Show the person the dry-run summary: operation, dollars, from, to, bill, date.
4. Add `--yes` only after they have explicitly agreed to that amount and those endpoints. "Move $123.45 from Checking to Groceries" is explicit. "Make the groceries pocket healthy" is not.
5. If they already gave the amount, the source, and the destination in the same request, you still dry-run first and show the plan. You may pass `--yes` in a second command after that dry-run succeeded and the plan matches what they asked.

Do not pass `--skip-check` or `--force` unless they asked, and you have said what the guard was blocking.

### Money movement

- `transfers create` and `pockets set` call `initiateTransfer`. There is no idempotency key.
- Same from, to, and amount inside 10 minutes exits 4. Do not add `--force` to get past that until `crew transactions list --limit 10` shows whether the first one landed.
- On exit 1 for a transfer (network error, outcome unknown), do not retry. The attempt is already logged. Read transactions, then ask the person.
- `pockets set` computes the delta from the live balance. If the dry-run says no-op, stop. If it warns that the source is short, stop and say so.
- Do not send money to another household member's pocket unless the person named that destination.
- Do not sweep "the rest" into a pocket they did not name.

### Bills

- Extra payment (does not consume the scheduled occurrence): `crew bills pay-extra --bill 'Electric Co' --transaction <id>`.
- Pay one occurrence: `crew bills pay-occurrence ... --date YYYY-MM-DD`. This mutation was verified live. The date matters. Read the bill's next due date before you choose it.
- Already on that bill: no-op, exit 0. Already on a different bill: exit 4. Dry-run `bills unassign`, then unassign with `--yes` only if they want it detached, then attach again.
- `bills create` is a dry run first, then `--yes` once the person has agreed to the name, amount, schedule, and match rule. It refuses a duplicate exact name (exit 4). A yearly bill is `--frequency monthly --interval 12`. Use a tight match range so unrelated purchases from the same merchant do not match. It attaches no card.
- `bills attach-card '<bill>' <card>` sets the card on a bill. The card is its last 4 digits, its name, or `id:<id>` (read `crew cards list` first). Dry-run, show the bill's current card, then `--yes`. Already attached: no-op. Only an ACTIVATED card can be attached.
- `bills delete` is exact name only, and it is not reversible from this CLI. Dry-run, quote the name and the reserved amount, and wait for a yes that includes the bill name.
- `bills update` merges into the current rule. Dry-run and show the merged rule before `--yes`. This write was not confirmed live.

### Cards

- `crew cards list --json` shows every card with its status, debit or credit, virtual or physical, pocket, and attached bills. Deactivated cards are hidden unless `--all`.
- `cards cancel <card>` is permanent. Dry-run first. It is refused (exit 4) while a bill is attached; move the bill with `bills attach-card` instead of passing `--force`. Do not pass `--force` unless the person asked and you have said which bills lose their card. A card that is already deactivating or deactivated is a no-op.
- `cards update <card> --pocket <pocket>` moves a virtual card to another pocket. It sends only the card id and the pocket id, so name, color, and limits are not touched. Physical cards are refused (exit 2).

### Pocket plan

- `plan set` changes the monthly target. It does not move the current balance. `updateAllocation` was verified live.
- `plan create` and `plan delete` were not confirmed live. Say that before `--yes`.
- Delete needs `--confirm-name` equal to the pocket name, plus `--yes`. Show the dry-run first.
- If create exits 4 because a plan exists, switch to `plan set`. Do not delete and recreate to change an amount.

## Idempotency

Agents retry. These repeats are safe:

- `auth sms-verify` after SMS is already verified: no-op.
- `auth email-verify` when already logged in: no-op.
- `pockets set` to the current balance: no-op.
- `pay-extra` / `pay-occurrence` when the transaction is already on that bill: no-op.
- `unassign` when it is not on a bill: no-op.
- `auth logout` when nothing is stored: success.

These repeats are not safe to force:

- `transfers create` of the same amount (exit 4, or a second real transfer if you pass `--force`).
- `plan create` when one exists (exit 4). Use `plan set`.
- `bills delete` (a second `--yes` is a second delete attempt).
- `bills create` with `--allow-duplicate` (a second `--yes` makes a second bill).
- `cards update` and `bills attach-card` when the card is already there: no-op, exit 0.
- `cards cancel` (a second `--yes` on a card that is still deactivating is a no-op, but a cancelled card cannot be brought back from this CLI).

## Output and exit codes

Parse `--json`. Ignore decorative tables for decisions.

| Code | Meaning | What you do |
|---|---|---|
| 0 | Ok, including a no-op | Read `noop` if present |
| 1 | Network or GraphQL error | Do not blind-retry a write. Say the `hint` |
| 2 | Usage | Fix the argv from the `hint`. Do not retry unchanged |
| 3 | Auth | Stop. Tell the person the next auth command |
| 4 | Safeguard | Stop. Explain the guard. Do not pass `--force` on your own |

`--verbose` logs URLs, not tokens. Prefer it when a section failed (`section_errors` in the JSON).

## Editing this repository

- Tests stay offline. `python -m unittest discover -s tests -v`.
- Fixtures stay fictional (`Groceries`, `Electric Co`, `$123.45`). No real household names, balances, merchants, or ids.
- Do not commit `~/.crew-api`, tokens, or Crew's compiled web-app JS or HTML.
- A new write defaults to dry-run and has `--help` examples.
- Do not mark an operation "verified live" in `docs/api-operations.md` unless it was actually run.

Skills for the common jobs: `skills/crew-balances`, `skills/crew-bills`, `skills/crew-attach-transaction`, `skills/crew-move-money`, `skills/crew-pocket-plan`.
