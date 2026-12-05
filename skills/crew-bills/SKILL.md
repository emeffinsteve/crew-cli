---
name: crew-bills
description: >
  Review Crew bills and the Autopilot shortfall with the crew CLI. Use when
  the user asks what bills are due, what is overdue, whether Autopilot has
  enough, or what the next funding amount is.
---

# Review bills and the Autopilot shortfall

Use the `crew` command. Do not call the Crew API yourself.

## Before any command

Run `crew auth status`. Exit code 3: stop and relay the login hint. Do not ask for a token or an OTP in chat.

## Reads

```bash
crew bills list
crew bills list --due-within 14
crew bills list --overdue --json
crew autopilot status
crew autopilot status --plans --json
```

Bill amounts in `--json` are integer cents.

`autopilot status` prints a "not enough for your bills" line when it sees a projected shortfall or a negative funding or checking pocket. Tell the user that line is a heuristic. Crew does not publish the exact banner rule. Quote `shortfall.projected_nsf_date` and `funding` from the JSON when they are present.

`section_errors` means one read failed and the others still returned. Mention which section failed. Re-run that command with `--verbose` only if the user wants the request names. It does not print the token.

## Do not

- Do not delete, update, or attach a payment in this skill. Those are separate decisions. Attaching a transaction is the `crew-attach-transaction` skill.
- Do not pass `--yes`.
- Income figures from `--plans` are the funding plan, not a balance. `crew income list --json` is the income detail, and it is read-only.
