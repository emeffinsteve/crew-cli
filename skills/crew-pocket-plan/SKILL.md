---
name: crew-pocket-plan
description: >
  Adjust a Crew Autopilot pocket plan (the monthly allocation) with the crew
  CLI. Use when the user wants to change how much is set aside for a pocket
  each month, not when they want to move the current balance.
---

# Adjust a pocket plan

The pocket plan is the monthly target Autopilot aims at a pocket. It is not the pocket's current balance. Moving cash is the `crew-move-money` skill.

`plan set` calls `updateAllocation`, which was verified live. `plan create` and `plan delete` are implemented and were not confirmed live. Say that before you pass `--yes` on create or delete.

## Before any command

`crew auth status`. Exit 3: stop and tell the user to run `crew login`. Do not ask for a token or an OTP in chat.

## Read

```bash
crew plan list
crew plan list --pocket Groceries --json
```

`--monthly` on the CLI is dollars. JSON `monthly` is cents. The per-contribution figure is the API's number when present. Otherwise a weekly contribution is derived (`monthly * 84 / 365.25` cents). $123.00 a month, weekly, is $28.29. Mention when the CLI marks it derived.

## Change an existing plan

```bash
crew plan set --pocket Groceries --monthly 123
```

The dry-run shows the full input, including fields you did not set (they are copied from the current allocation). Show that to the user. Then:

```bash
crew plan set --pocket Groceries --monthly 123 --frequency weekly --yes
```

Flags you can also set: `--frequency`, `--interval`, `--anchor-date`, `--end-date`, `--nickname`, `--do-not-exceed`, `--allow-exceed`.

## Create

Only when `plan list` has no allocation for that pocket. `--anchor-date` is required. Default frequency is weekly.

```bash
crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15
crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15 --yes
```

Exit 4 means one already exists. Switch to `plan set`. Do not delete and recreate to change an amount.

## Delete

Dry-run first. Execution needs both `--yes` and `--confirm-name` matching the pocket name. This was not confirmed live.

```bash
crew plan delete --pocket Groceries
crew plan delete --pocket Groceries --confirm-name Groceries --yes
```

Quote the pocket name from the dry-run and wait for the user to confirm that name.
