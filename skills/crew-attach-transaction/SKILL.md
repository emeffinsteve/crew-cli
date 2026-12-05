---
name: crew-attach-transaction
description: >
  Attach a Crew transaction to a bill with the crew CLI, either as an extra
  payment or as a specific scheduled occurrence. Use when the user wants to
  assign, pay, or unassign a transaction on a bill.
---

# Attach a transaction to a bill

Use the `crew` command. The first write is always a dry run. Pass `--yes` only after the user confirms the bill, the transaction, and whether it is an extra payment or a dated occurrence.

## Before any command

`crew auth status`. Exit 3: stop and tell the user to run `crew login`. Do not ask for a token or an OTP in chat.

## Find the ids

```bash
crew transactions list --since 30d --limit 30 --json
crew bills list --json
```

Copy `id` values from that JSON. Do not invent them. Amounts are cents.

Decide which write:

- Extra payment, does not consume the scheduled occurrence: `pay-extra`.
- Pay one scheduled date: `pay-occurrence` with that occurrence's `YYYY-MM-DD`. Read `next_due` on the bill before you choose the date. This is the write that was verified live (`assignTransactionToBillPaymentByDate`).

## Dry run, then stop

```bash
crew bills pay-extra --bill 'Electric Co' --transaction <txn-id>
crew bills pay-occurrence --bill 'Electric Co' --transaction <txn-id> --date 2026-12-15
```

Show the user the operation name, the bill, the transaction, and the date. Add `--yes` only after they agree.

```bash
crew bills pay-extra --bill 'Electric Co' --transaction <txn-id> --yes
```

## Outcomes

- Exit 0 and `noop`: the transaction is already on that bill. Stop.
- Exit 4, already on another bill: do not pass `--skip-check`. Dry-run unassign, and unassign with `--yes` only if they want it detached.

```bash
crew bills unassign --transaction <txn-id>
crew bills unassign --transaction <txn-id> --yes
```

Unassign was not confirmed live. Say that before `--yes`.

- Exit 1 on a write: do not retry blindly. Read `crew transactions list --limit 10` and the bill again.
