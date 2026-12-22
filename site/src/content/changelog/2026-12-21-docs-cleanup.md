---
title: Published docs drop 18 mutations and show a version
summary: docs.trycrew.com showed Version 1.0.0 on December 21, 2026. The published list is 2 queries and 77 mutations, down from 95 mutations on December 4.
date: "2026-12-21"
date_label: Dec 21, 2026 (ET)
feed: drift
chip: Schema drift
chip_variant: warning
evidence: captured
order: 15
---

On December 21, 2026 the published reference at docs.trycrew.com showed "Version: 1.0.0" at the top. The December 4 snapshot had no version string.

The published root list went from 2 queries and 95 mutations (97) to 2 queries and 77 mutations (79). Eighteen mutations are gone.

Nine of those were already marked deprecated on December 4:

- `assignTransactionToBillPayment`
- `consentToESignAgreement`
- `createProvisionalCopyForWalletSync`
- `initializeProvisionalDebitCardSync`
- `logout`
- `manuallyTriggerRule`
- `resendChildInvite`
- `saveQuilttAccount`
- `skipBillPayment`

Nine had no deprecated mark in that snapshot:

- `addChild`
- `addParent`
- `addRecipientAccount`
- `bulkSetSubaccountVisibility`
- `markRuleBroken`
- `reassignTransfer`
- `unsetSpendSubaccount`
- `updatePayment`
- `updateTransfer`

December 4 marked 10 mutations deprecated. Nine of those names are in the removed list above. The tenth is still not recorded in this repository, and it was not among the 18 removals.

Published types went from 535 to 489. The 46 removed types are mostly inputs and payloads for those 18 mutations, plus `Allowance`, `AllowanceSchedule`, `BalanceFrequency`, `BalanceOverTime`, `BillPreview`, `BillPreviewResult`, `BillReservePreview`, `ReferralBonusConnection`, `ReferralBonusEdge`, `UserAccount`, and `UserAccountRelationship`.

Legacy fields were removed on 11 types, including these. On `Bill`: `annualizedAmount`, `averagedAmount`, `dayOfMonth`, `dayOfWeek`. On `Account`: `balanceOverTime`, `isSetAsAutopay`, `pendingBalance`, `pendingTransfers`, `userAccounts`, `visibleSubaccountBalanceOverTime`. On `Subaccount`: `balance`, `balanceOverTime`, `pendingCheckDeposits`, `pendingTransfers`, `userAccounts`. On `DebitCard`: `activeProvisionalDebitCard`, `isAttachedToBill`, `transactions`. On `BillReserve`: `dateFundingPlans`, `hypotheticalReserveAmount`, `reservedAmountPreview`. On `BillReserveFundingSettings`: `dayOfMonth`, `dayOfWeek`, `source`. On `UpdateBillReserveSettingsInput`: `fundingSource`. On `User`, 12 legacy fields, including `allowance`, `referralBonuses`, `scheduledTransfers`, and `activePhysicalDebitCard`.

`Account.billPreviewTransactions` gained the argument `daysOfMonth: [Int!]`. The same day, Crew announced custom twice-a-month days for bills and paychecks. `DisputeStatus` gained `WITHDRAWN`.

The documents in `src/crewcli/queries.py` do not call the removed mutations, and they do not select the fields those types dropped. A read-only check of this CLI on December 21, 2026 found no breakage. Published flags on the operation pages still follow the December 4 snapshot.
