---
name: crew-move-money
description: >
  Move money between Crew pockets with the crew CLI, either a fixed amount
  or enough to reach a target balance. Use when the user asks to transfer,
  top up a pocket, or set a pocket's balance.
---

# Move money between pockets

Use the `crew` command. `initiateTransfer` has no idempotency key. Dry-run first. Do not retry a failed or duplicate transfer on your own.

## Before any command

`crew auth status`. Exit 3: stop and tell the user to run `crew login`. Do not ask for a token or an OTP in chat.

## Read the endpoints

```bash
crew pockets list --json
crew transfers destinations --json
```

Resolve names from that output. If the CLI says a name is ambiguous, ask. Do not send money to another person's pocket unless the user named that destination.

## Fixed amount

```bash
crew transfers create --from Checking --to Groceries --amount 123.45
```

Show from, to, and dollars from the dry-run. Then, only if they confirm:

```bash
crew transfers create --from Checking --to Groceries --amount 123.45 --yes
```

## Target balance

`pockets set` moves the difference between the cleared balance and `--to`.

```bash
crew pockets set --pocket Groceries --to 200 --from Checking
crew pockets set --pocket Groceries --to 200 --from Checking --yes
```

- `noop` means it is already at the target. Stop.
- A warning that the source is short: stop and tell the user. Do not add `--yes` over that warning unless they explicitly accept it.
- `--from` must be a different pocket.

## When the CLI refuses

- Exit 4, identical transfer within 10 minutes: do not pass `--force` until `crew transactions list --limit 10` shows whether the first transfer happened. Tell the user.
- Exit 1, network error: do not retry. The attempt is logged as unknown. Read transactions, then ask.

Setting a pocket's *plan* (monthly target) is a different command. Use the `crew-pocket-plan` skill. `pockets set` changes the current balance only.
