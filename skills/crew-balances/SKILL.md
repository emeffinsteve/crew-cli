---
name: crew-balances
description: >
  Check Crew pocket balances with the crew CLI. Use when the user asks what
  is in their pockets, how much Checking or a named pocket holds, or for a
  balance snapshot before moving money.
---

# Check balances and pockets

Use the `crew` command. Do not call the Crew API yourself.

## Before any command

Run `crew auth status`. If the exit code is 3, stop and tell the user to run `crew login`. Do not ask them to paste a token or an OTP into the chat.

## Read

```bash
crew pockets list
crew pockets list --json
crew pockets list --name Groceries
crew pockets list --type SAVINGS --json
crew pockets list --all
```

BILL pockets are hidden unless `--all` or `--type BILL`.

`--json` balances are integer cents. $123.45 is `12345`. Say dollars to the user.

Also useful when they ask where a transfer could go:

```bash
crew transfers destinations --json
```

## Do not

- Do not pass `--yes`. This skill is read-only.
- Do not invent pocket ids. Copy them from the JSON.
- If a name is ambiguous, the CLI exits 2 and lists matches. Ask which one.
- Pocket cleared balance is not the pocket plan. The monthly target is `crew plan list`.
