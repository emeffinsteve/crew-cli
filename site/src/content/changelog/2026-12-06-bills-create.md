---
title: crew 0.2.0 adds bills create
summary: crew bills create makes a bill from the command line. It is a dry run until you pass --yes.
date: "2026-12-06"
date_label: Dec 6, 2026 (ET)
feed: docs
chip: Release
chip_variant: strong
evidence: tested
order: 5
---

`crew bills create` sends `createBill` with a name, amount, first due date, schedule, and an optional match rule (text, minimum, maximum). The dry run prints the exact variables and sends nothing. A second bill with the same exact name is refused unless you pass `--allow-duplicate`. No card or funding is attached. A yearly bill is `--frequency monthly --interval 12`. Release notes are on [GitHub](https://github.com/emeffinsteve/crew-cli/releases).
