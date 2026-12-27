# API operations

Index of the Crew individual GraphQL API as this CLI uses it, and of operations found in the Crew web app in December 2026. Each row has the operation name, variables, and top-level return fields. This file is not Crew's source, and it does not include the web app's compiled JavaScript or HTML.

- GraphQL: `POST https://api.trycrew.com/willow/graphql`
- Body: `{"query": "...", "variables": {...}, "operationName": "..."}`
- Auth header: `Authorization: Bearer <token>`, after REST login at `https://api.trycrew.com/willow/auth` (see the README)

Money on the wire is integer cents. The CLI speaks dollars. IDs are opaque Relay global IDs. Dates are `YYYY-MM-DD`.

Introspection is disabled. The published reference is [docs.trycrew.com](https://docs.trycrew.com/). The "published" notes below use that reference as fetched on 2026-12-04: two root queries (`currentUser`, `cashDepositLocations`) and 95 mutations. That snapshot was not re-fetched when this repository was packaged. A re-read on 2026-12-21 is recorded in the docs portal: the same two queries, 77 mutations, and a Version 1.0.0 string on the docs site. The published column in this file still follows 2026-12-04. Crew can change the schema without notice.

## How to read the status words

**Published root field.** The root field is in that docs snapshot. Examples: `currentUser`, `initiateTransfer`, `deleteBill`, `createUnscheduledBillPayment`. The web app's operation name (`InitiateTransferRuth`, `AutopilotPlanOverview`) is chosen by the client. The docs do not list those names.

**Not in published docs.** The root field was absent from that snapshot. That label covers two different cases:

- A mutation the docs do not list, such as `updateAllocation`, `createAllocation`, `deleteAllocation`, or `assignTransactionToBillPaymentByDate`. On 2026-12-04 the published docs deprecated `assignTransactionToBillPayment` and named the by-date replacement, which was not in the mutation list. On 2026-12-21 that deprecated name was removed from the published list. The by-date replacement is still absent.
- A query that starts at Relay `node(id:)`, or at some other field outside the two published root queries (for example `earliestUpcomingFundingDate`). `node` is how the web app loads one bill, account, allocation, or funding plan by id. This CLI does the same. It is ordinary, and it was still absent from the published root-query list.

**Verified live.** A write whose request and result shape were confirmed on a live account while this CLI was built. Only two writes qualify: `updateAllocation` and `assignTransactionToBillPaymentByDate`. This document does not include identifiers or amounts from that check.

**Used.** The call was exercised on a live account: the reads this CLI makes, `createBill`, `deleteBill`, `initiateTransfer`, `createUnscheduledBillPayment` (extra bill payment), `attachVirtualDebitCardToBill`, `cancelDebitCard`, and `updateVirtualDebitCard`. "Used" means it succeeded at least once. It is not a promise about every selected field.

**Implemented, not confirmed live.** The CLI can send it. The build notes do not record a live confirmation. Dry-run it, and treat a failure as schema drift.

**Unverified.** The name, variables, and return fields were recorded from the web app's GraphQL documents. This CLI does not call it.

## What this CLI calls

The documents the CLI sends are in `src/crewcli/queries.py`. Some of them were not in the 140-operation web-app index at the bottom of this page, because they lived in a shared utilities chunk: `AllAccounts`, `ActivityList`, `ActivityDetail`, `TransferScreen`, `UnassignTransactionFromBill`, `AutopilotReserveProjectionScreen`, `PocketPlanScreen`, and `ArchiveBill`.

| CLI command | Operation | Root field | Variables | Published? | Checked? |
|---|---|---|---|---|---|
| `auth status --check` | `CurrentUser` | `currentUser` | none | yes (`currentUser`) | used (read) |
| `pockets list` | `AllAccounts` | `currentUser` | none | yes (`currentUser`) | used (read) |
| `pockets list` | `AccountsTile` | `currentUser`, `node` | `$id: ID!`, `$types: [SubaccountType!]` | `node` is not a published root query | used (read) |
| `bills list`, and parts of autopilot and income | `AutopilotPlanOverview` | `currentUser` | `$date: Date!` | yes (`currentUser`) | used (read) |
| `autopilot status` | `ReserveBalanceOverviewTile` | `currentUser` | none | yes (`currentUser`) | used (read) |
| `autopilot status` | `AutopilotReserveProjectionScreen` | `currentUser` | none | yes (`currentUser`) | used (read) |
| `bills update` (merge the current match rule) | `BillDetailsScreen` | `node` | `$billId: ID!`, `$date: Date!` | `node` is not a published root query | used (read) |
| `plan list` | `PocketPlanScreen` | `currentUser` | `$date: Date!` | yes (`currentUser`) | used (read) |
| `plan set` (load the current allocation) | `ExistingPocketAllocation` | `node` | `$allocationId: ID!` | `node` is not a published root query | used (read) |
| `income list` | `BudgetIncomeScreen` | `earliestUpcomingFundingDate`, `currentUser` | none | `earliestUpcomingFundingDate` is not a published root query | used (read) |
| `income list` | `PaycheckFundingPlanDetails` | `node` | `$id: ID!` | `node` is not a published root query | used (read) |
| `transactions list` | `ActivityList` | `node` | `$accountId`, `$cursor`, `$pageSize`, `$searchFilters`, `$sort` | `node` is not a published root query | used (read) |
| pre-check for pay-extra, pay-occurrence, and unassign | `ActivityDetail` | `currentUser` and the transaction node | `$activityId: ID!` | `currentUser` is published | used (read) |
| `transfers destinations` | `TransferScreen` | `currentUser` | none | yes (`currentUser`) | used (read) |
| `bills pay-extra` | `CreateUnscheduledBillPayment` | `createUnscheduledBillPayment` | `$input: CreateUnscheduledBillPaymentInput!`, `$date: Date!` | yes | used (extra bill payment) |
| `bills pay-occurrence` | `AssignTransactionToBillPaymentByDate` | `assignTransactionToBillPaymentByDate` | `$input: AssignTransactionToBillPaymentByDateInput!`, `$date: Date!` | no | verified live (write) |
| `bills unassign` | `UnassignTransactionFromBill` | `unassignTransactionFromBill` | `$input: UnassignTransactionFromBillInput!` | yes | implemented, not confirmed live |
| `bills create` | `CreateBill` | `createBill` | `$input: CreateBillInput!` | yes | used |
| `bills attach-card` | `AttachVirtualDebitCardToBill` | `attachVirtualDebitCardToBill` | `$input: AttachVirtualDebitCardToBillInput!` (`billId`, `debitCardId`) | yes | used |
| `cards list`, and the card lookup for `cards cancel`, `cards update`, `bills attach-card` | `CardsList` | `currentUser` | none | yes (`currentUser`) | used (read) |
| `cards cancel` | `CancelDebitCard` | `cancelDebitCard` | `$input: CancelDebitCardInput!` (`debitCardId`) | yes | used |
| `cards update` | `UpdateVirtualDebitCard` | `updateVirtualDebitCard` | `$input: UpdateVirtualDebitCardInput!` (`debitCardId`, `subaccountId` only) | yes | used |
| `bills update` | `UpdateBill` | `updateBill` | `$input: UpdateBillInput!` | yes | implemented, not confirmed live |
| `bills delete` | `ArchiveBill` | `deleteBill` | `$input: DeleteBillInput!` (`billId`) | yes (`deleteBill`) | used |
| `transfers create`, `pockets set` | `InitiateTransferRuth` | `initiateTransfer` | `$input: InitiateTransferInput!` | yes | used (transfer) |
| `plan set` | `UpdatePocketAllocation` | `updateAllocation` | `$input: UpdateAllocationInput!` | no | verified live (write) |
| `plan create` | `CreatePocketAllocation` | `createAllocation` | `$input: CreateAllocationInput!` | no | implemented, not confirmed live |
| `plan delete` | `DeletePocketAllocation` | `deleteAllocation` | `$input: DeleteAllocationInput!` | no | implemented, not confirmed live |

`UpdateAllocationInput` fields a live save accepted: `allocationId`, `anchorDate`, `endDate`, `frequency`, `frequencyInterval`, `monthlyTargetAmount`, `doNotExceedTarget`, `nickname`. The monthly total is what the web UI edits. A weekly per-contribution amount is derived as `monthly * 84 * interval / 365.25` cents. $123.00 a month, weekly, is $28.29.

`AssignTransactionToBillPaymentByDate` takes `billId`, `cashTransactionId`, and `expectedDate` (`YYYY-MM-DD`). That pays one scheduled occurrence. `createUnscheduledBillPayment` takes `billId` and `cashTransactionId`. That is an extra payment and does not consume the scheduled occurrence.

`InitiateTransferInput` takes `accountFromId` and `accountToId` (an account id or a subaccount id), `amount` in cents, and an optional `memo`. There is no idempotency key.

`AttachVirtualDebitCardToBillInput` takes `billId` and `debitCardId`. That sets the card on the bill's match rule. `CancelDebitCardInput` takes `debitCardId`; the card goes to `DEACTIVATING`, then `DEACTIVATED`. `UpdateVirtualDebitCardInput` also accepts `name`, `cardColor`, `monthlyLimit` and `cancelAfter`; `cards update` sends only `debitCardId` and `subaccountId` (the pocket).

`DeleteBillInput` takes `billId`. The published mutation `undeleteBill` is not wired into this CLI.

### Login

REST, under `https://api.trycrew.com/willow/auth`.

| Step | Request | Result |
|---|---|---|
| 1 | `POST /willow/auth/send_sms_otp` with `{"phone": "5551234567"}` | `{"phone_id": "..."}` |
| 2 | `POST /willow/auth/auth_sms_otp` with `{"otp": "<sms code>", "phone_id": "..."}` | token in the `Authorization` response header. Body has a masked email and `isSingleFactor` |
| 3 | `POST /willow/auth/send_email_otp` with the step-2 token and `{"email": "you@example.com"}` | `{"email_id": "..."}` and a rotated token |
| 4 | `POST /willow/auth/auth_email_otp` with `{"otp": "<email code>", "email_id": "..."}` | session token |

Skip steps 3 and 4 when `isSingleFactor` is true. Every response may rotate the token. The CLI stores the new header before it reads the body. HTTP 401 marks the session unusable. There is no documented refresh grant and no documented token lifetime. Phone numbers are US or Canada and are sent as 10 digits.

## Writes this CLI does not send

These show up in the web app or in the published docs. They are not commands here:

- Income and paycheck funding-plan writes (create, update, delete). `crew income list` is read-only.
- `createBillsBulk`. `bills create` sends one `createBill` at a time.
- `undeleteBill`. Delete is one-way in this CLI.
- Card freeze and unfreeze, card creation and ordering, PIN, disputes, chat, applications, and profile edits.

## Web app operation index

140 operations. "This CLI" is `yes` only when the table above sends that operation. Every other row is unverified.

`node` in the returns column is Relay `node(id:)`, including when the document aliases it (`bill: node`, `allocation: node`).


### Pocket plan (allocations)

| Operation | Kind | Variables | Returns | Published docs | This CLI | Checked |
|---|---|---|---|---|---|---|
| `CreatePocketAllocation` | mutation | $input: CreateAllocationInput! | createAllocation | not in published docs (createAllocation) | yes | implemented, not confirmed live |
| `DeletePocketAllocation` | mutation | $input: DeleteAllocationInput! | deleteAllocation | not in published docs (deleteAllocation) | yes | implemented, not confirmed live |
| `UpdatePocketAllocation` | mutation | $input: UpdateAllocationInput! | updateAllocation | not in published docs (updateAllocation) | yes | verified live (write) |
| `BudgetScreen` | query | none | currentUser | published root field | no | unverified |
| `BudgetTopUpScreen` | query | none | currentUser | published root field | no | unverified |
| `EditPocketAllocationScreen` | query | none | earliestUpcomingFundingDate, currentUser | not in published docs (earliestUpcomingFundingDate) | no | unverified |
| `ExistingPocketAllocation` | query | $allocationId: ID! | node | not in published docs (node) | yes | used (read) |

### Income / Paycheck / Transfer funding plans

| Operation | Kind | Variables | Returns | Published docs | This CLI | Checked |
|---|---|---|---|---|---|---|
| `AssignTransactionToFundingEventByDate` | mutation | $input: AssignTransactionToFundingEventByDateInput! | assignTransactionToFundingEventByDate | not in published docs (assignTransactionToFundingEventByDate) | no | unverified |
| `CancelTransfer` | mutation | $input: CancelTransferInput! | cancelTransfer | published root field | no | unverified |
| `CreatePaycheckFundingPlan` | mutation | $input: CreatePaycheckFundingPlanInput! | createPaycheckFundingPlan | not in published docs (createPaycheckFundingPlan) | no | unverified |
| `CreateTransferFundingPlan` | mutation | $input: CreateTransferFundingPlanInput! | createTransferFundingPlan | not in published docs (createTransferFundingPlan) | no | unverified |
| `CreateUnscheduledFundingEvent` | mutation | $input: CreateUnscheduledFundingEventInput! | createUnscheduledFundingEvent | not in published docs (createUnscheduledFundingEvent) | no | unverified |
| `DeletePaycheckFundingPlan` | mutation | $input: DeletePaycheckFundingPlanInput! | deletePaycheckFundingPlan | not in published docs (deletePaycheckFundingPlan) | no | unverified |
| `DeleteTransferFundingPlan` | mutation | $input: DeleteTransferFundingPlanInput! | deleteTransferFundingPlan | not in published docs (deleteTransferFundingPlan) | no | unverified |
| `InitiateMultiTransfer` | mutation | $input: InitiateMultiTransferInput! | initiateMultiTransfer | published root field | no | unverified |
| `InitiateTransferRuth` | mutation | $input: InitiateTransferInput! | initiateTransfer | published root field | yes | used (transfer) |
| `UpdatePaycheckFundingPlan` | mutation | $input: UpdatePaycheckFundingPlanInput! | updatePaycheckFundingPlan | not in published docs (updatePaycheckFundingPlan) | no | unverified |
| `UpdateTransferFundingPlan` | mutation | $input: UpdateTransferFundingPlanInput! | updateTransferFundingPlan | not in published docs (updateTransferFundingPlan) | no | unverified |
| `BudgetIncomeScreen` | query | none | earliestUpcomingFundingDate, currentUser | not in published docs (earliestUpcomingFundingDate) | yes | used (read) |
| `PaycheckFundingEvents` | query | $fundingPlanId: ID! | node | not in published docs (node) | no | unverified |
| `PaycheckFundingPlanDetails` | query | $id: ID! | node | not in published docs (node) | yes | used (read) |

### Bills

| Operation | Kind | Variables | Returns | Published docs | This CLI | Checked |
|---|---|---|---|---|---|---|
| `AssignTransactionToBillPaymentByDate` | mutation | $input: AssignTransactionToBillPaymentByDateInput!, $date: Date! | assignTransactionToBillPaymentByDate | not in published docs (assignTransactionToBillPaymentByDate) | yes | verified live (write) |
| `AutoAssignTransactionToBillPayment` | mutation | $input: AutoAssignTransactionToBillPaymentInput! | autoAssignTransactionToBillPayment | published root field | no | unverified |
| `CreateBill` | mutation | $input: CreateBillInput! | createBill | published root field | yes | used |
| `CreateBillsBulk` | mutation | $input: CreateBillsBulkInput! | createBillsBulk | published root field | no | unverified |
| `CreateUnscheduledBillPayment` | mutation | $input: CreateUnscheduledBillPaymentInput!, $date: Date! | createUnscheduledBillPayment | published root field | yes | used (extra bill payment) |
| `UpdateBill` | mutation | $input: UpdateBillInput! | updateBill | published root field | yes | implemented, not confirmed live |
| `BillDetailsScreen` | query | $billId: ID!, $date: Date! | node | not in published docs (node) | yes | used (read) |
| `BillNextPaymentDate` | query | $frequency: ScheduleFrequency!, $frequencyInterval: Int!, $anchorDate: Date!, $startDate: Date! | nextDateForSchedule | not in published docs (nextDateForSchedule) | no | unverified |
| `BillPayments` | query | $billId: ID!, $date: Date! | node | not in published docs (node) | no | unverified |
| `BillUpcomingDates` | query | $frequency: ScheduleFrequency!, $frequencyInterval: Int!, $anchorDate: Date!, $startDate: Date!, $endDate: Date! | upcomingDatesForSchedule | not in published docs (upcomingDatesForSchedule) | no | unverified |

### Autopilot / Reserve

| Operation | Kind | Variables | Returns | Published docs | This CLI | Checked |
|---|---|---|---|---|---|---|
| `CreatePocketReassignmentRule` | mutation | $input: CreateReassignmentRuleInput! | createReassignmentRule | published root field | no | unverified |
| `DeletePocketReassignmentRule` | mutation | $input: DeleteReassignmentRuleInput! | deleteReassignmentRule | published root field | no | unverified |
| `EditPocketReassignmentRule` | mutation | $input: UpdateReassignmentRuleInput! | updateReassignmentRule | published root field | no | unverified |
| `ReprioritizeRules` | mutation | $input: AdjustRulePrioritiesInput! | adjustRulePriorities | not in published docs (adjustRulePriorities) | no | unverified |
| `RunRuleNow` | mutation | $input: RunRuleNowInput! | runRuleNow | published root field | no | unverified |
| `SetOpenedAutopilotTab` | mutation | $userId: ID! | updateUserFlag | published root field | no | unverified |
| `SkipNextContribution` | mutation | $fundingPlanId: ID!, $expectedDate: Date! | skipFundingEventByDate | not in published docs (skipFundingEventByDate) | no | unverified |
| `ToggleBillReserveEnabled` | mutation | $input: ToggleBillReserveEnabledInput! | toggleBillReserveEnabled | not in published docs (toggleBillReserveEnabled) | no | unverified |
| `TopUpReserve` | mutation | $input: TopUpBillReserveInput! | topUpBillReserve | not in published docs (topUpBillReserve) | no | unverified |
| `UpdateAutopaySettings` | mutation | $input: UpdateAutopaySettingsInput! | updateAutopaySettings | published root field | no | unverified |
| `UpdateBillReserveSettings` | mutation | $input: UpdateBillReserveSettingsInput! | updateBillReserveSettings | published root field | no | unverified |
| `AutopilotPlanOverview` | query | $date: Date! | currentUser | published root field | yes | used (read) |
| `AutopilotTile` | query | none | currentUser | published root field | no | unverified |
| `BillReserveDialog` | query | none | currentUser | published root field | no | unverified |
| `BillReserveRecalculating` | query | none | currentUser | published root field | no | unverified |
| `CustomRuleConflictCallout` | query | $accountId: ID! | currentUser, node | not in published docs (node) | no | unverified |
| `ReserveBalanceOverviewTile` | query | none | currentUser | published root field | yes | used (read) |
| `ReserveDetailsScreen` | query | $date: Date! | currentUser | published root field | no | unverified |
| `SmartBankingReassignmentRules` | query | none | currentUser | published root field | no | unverified |

### Cards

| Operation | Kind | Variables | Returns | Published docs | This CLI | Checked |
|---|---|---|---|---|---|---|
| `ActivateDebitCards` | mutation | $input: ActivateDebitCardsInput! | activateDebitCards | published root field | no | unverified |
| `CancelDebitCard` | mutation | $input: CancelDebitCardInput! | cancelDebitCard | published root field | yes | used |
| `CancelDebitCardOrder` | mutation | $input: CancelDebitCardOrderInput! | cancelDebitCardOrder | published root field | no | unverified |
| `CreateCreditReplacementCard` | mutation | $debitCardId: ID! | createCreditReplacementCard | not in published docs (createCreditReplacementCard) | no | unverified |
| `FreezeDebitCardScottie` | mutation | $input: FreezeDebitCardInput! | freezeDebitCard | published root field | no | unverified |
| `SetCardGiftMode` | mutation | $input: SetCardGiftModeInput! | setCardGiftMode | not in published docs (setCardGiftMode) | no | unverified |
| `SetHasSeenCreditCardCallout` | mutation | $userId: ID! | updateUserFlag | published root field | no | unverified |
| `UnfreezeDebitCardScottie` | mutation | $input: UnfreezeDebitCardInput! | unfreezeDebitCard | published root field | no | unverified |
| `UpdateVirtualDebitCard` | mutation | $input: UpdateVirtualDebitCardInput! | updateVirtualDebitCard | published root field | yes | used |
| `UpsertDebitCardOrder` | mutation | $input: UpsertDebitCardOrderInput! | upsertDebitCardOrder | published root field | no | unverified |
| `CardActivationInFlightCards` | query | none | currentUser | published root field | no | unverified |
| `DebitCardEligibility` | query | $subjectUserId: ID! | node | not in published docs (node) | no | unverified |
| `DebitCardNode` | query | $id: ID! | node | not in published docs (node) | no | unverified |
| `DebitCardOrder` | query | $type: DebitCardType! | metalCardFee, currentUser | not in published docs (metalCardFee) | no | unverified |
| `FamilyProvisionalCards` | query | none | currentUser | published root field | no | unverified |

### Pockets / Activity / Transactions

| Operation | Kind | Variables | Returns | Published docs | This CLI | Checked |
|---|---|---|---|---|---|---|
| `CreateDispute` | mutation | $input: CreateDisputeInput! | createDispute | not in published docs (createDispute) | no | unverified |
| `DeleteCashTransactionReceipt` | mutation | $input: DeleteCashTransactionReceiptInput! | deleteCashTransactionReceipt | not in published docs (deleteCashTransactionReceipt) | yes | not run live |
| `SetActiveSpendPocket` | mutation | $input: SetSpendSubaccountInput! | setSpendSubaccount | published root field | no | unverified |
| `SetAllowOverspending` | mutation | $input: SetAllowOverspendingInput! | setAllowOverspending | published root field | no | unverified |
| `SetPostSpendPocketAssignment` | mutation | $input: SetPostSpendPocketAssignmentInput! | setPostSpendPocketAssignment | published root field | no | unverified |
| `ToggleSubaccountVisibility` | mutation | $input: SetSubaccountVisibilityInput! | setSubaccountVisibility | published root field | no | unverified |
| `UndoCashTransaction` | mutation | $input: UndoCashTransactionInput! | undoCashTransaction | published root field | no | unverified |
| `UnmarkCashTransactionGift` | mutation | $input: UnmarkCashTransactionGiftInput! | unmarkCashTransactionGift | not in published docs (unmarkCashTransactionGift) | no | unverified |
| `UpdateCashTransaction` | mutation | $input: UpdateCashTransactionInput! | updateCashTransaction | published root field | no | unverified |
| `UploadCashTransactionReceipt` | mutation | $input: UploadCashTransactionReceiptInput! | uploadCashTransactionReceipt | not in published docs (uploadCashTransactionReceipt) | yes | upload verified live |
| `ExternalAccounts` | query | none | currentUser | published root field | no | unverified |
| `MerchantGroups` | query | $searchText: String!, $types: [CashTransactionType], $positiveOnly: Boolean | currentUser | published root field | no | unverified |
| `SplitTransactionScreen` | query | $transactionId: ID! | currentUser, node | not in published docs (node) | no | unverified |
| `SubaccountsWithSettings` | query | $accountOrUserId: ID!, $types: [SubaccountType!] | node | not in published docs (node) | no | unverified |
| `TransactionUpdatesPoller` | query | none | currentUser | published root field | no | unverified |
| `UpdateCashTransactionDecline` | mutation | $input: UpdateCashTransactionDeclineInput! | updateCashTransactionDecline | not in published docs (updateCashTransactionDecline) | no | unverified |

### Home

| Operation | Kind | Variables | Returns | Published docs | This CLI | Checked |
|---|---|---|---|---|---|---|
| `DismissPrompt` | mutation | $input: DismissPromptInput! | dismissPrompt | published root field | no | unverified |
| `DismissTakeover` | mutation | $input: DismissTakeoverInput! | dismissTakeover | published root field | no | unverified |
| `AccountInterestDetails` | query | $accountId: ID! | node | not in published docs (node) | no | unverified |
| `AccountOrSubaccountNode` | query | $id: ID! | currentUser, node | not in published docs (node) | no | unverified |
| `AccountsTile` | query | $id: ID!, $types: [SubaccountType!] | currentUser, node | not in published docs (node) | yes | used (read) |
| `ActiveUserTakeover` | query | none | currentUser | published root field | no | unverified |
| `EntityNode` | query | $id: ID! | node | not in published docs (node) | no | unverified |
| `FamilyIsSingleAccount` | query | none | currentUser | published root field | no | unverified |
| `MoveToCreditToDo` | query | none | currentUser | published root field | no | unverified |
| `PocketDropdown` | query | $accountId: ID! | currentUser, node | not in published docs (node) | no | unverified |
| `SingleAccountDetails` | query | $id: ID! | node | not in published docs (node) | no | unverified |
| `UserPrompts` | query | none | currentUser | published root field | no | unverified |

### Other / account / chat / onboarding

| Operation | Kind | Variables | Returns | Published docs | This CLI | Checked |
|---|---|---|---|---|---|---|
| `AddChatMessageReaction` | mutation | $input: AddChatMessageReactionInput! | addChatMessageReaction | not in published docs (addChatMessageReaction) | no | unverified |
| `ConsentToLegalAgreements` | mutation | $documents: [UserConsentDocument!]! | consentToLegalAgreements | not in published docs (consentToLegalAgreements) | no | unverified |
| `CreateIdentityVerificationForApplication` | mutation | $input: CreateIdentityVerificationForApplicationInput! | createIdentityVerificationForApplication | not in published docs (createIdentityVerificationForApplication) | no | unverified |
| `GenerateAccountDocument` | mutation | $input: GenerateAccountDocumentInput! | generateAccountDocument | not in published docs (generateAccountDocument) | no | unverified |
| `GenerateInterestIncomeForm` | mutation | $input: GenerateInterestIncomeFormInput! | generateInterestIncomeForm | not in published docs (generateInterestIncomeForm) | no | unverified |
| `GenerateSetPinToken` | mutation | $input: GenerateSetPinTokenInput! | generateSetPinToken | published root field | no | unverified |
| `GenerateStatement` | mutation | $input: GenerateStatementInput! | generateStatement | not in published docs (generateStatement) | no | unverified |
| `GenerateViewSadToken` | mutation | $input: GenerateViewSadTokenInput! | generateViewSadToken | published root field | no | unverified |
| `HandleStepUpFailure` | mutation | none | handleUserApplicationStepUpFailure | not in published docs (handleUserApplicationStepUpFailure) | no | unverified |
| `MarkChatMessagesRead` | mutation | $input: MarkChatMessagesReadInput! | markChatMessagesRead | not in published docs (markChatMessagesRead) | no | unverified |
| `MigrateDualAccounts` | mutation | $input: MigrateDualAccountsAsyncInput! | migrateDualAccountsAsync | not in published docs (migrateDualAccountsAsync) | no | unverified |
| `OptOutOfCredit` | mutation | none | optOutOfCredit | not in published docs (optOutOfCredit) | no | unverified |
| `RecordRiskSession` | mutation | $input: RecordRiskSessionInput! | recordRiskSession | not in published docs (recordRiskSession) | no | unverified |
| `RemoveChatMessageReaction` | mutation | $input: RemoveChatMessageReactionInput! | removeChatMessageReaction | not in published docs (removeChatMessageReaction) | no | unverified |
| `ResendPartnerInvite` | mutation | $input: ResendPartnerInviteInput! | resendPartnerInvite | published root field | no | unverified |
| `ResubmitFrozenCreditApplication` | mutation | none | resubmitFrozenCreditApplication | not in published docs (resubmitFrozenCreditApplication) | no | unverified |
| `SendChatMessage` | mutation | $input: SendChatMessageInput! | sendChatMessage | not in published docs (sendChatMessage) | no | unverified |
| `SetAbusedReferralCodeFlag` | mutation | $userId: ID! | updateUserFlag | published root field | no | unverified |
| `SetDismissedChildInviteCallout` | mutation | $userId: ID! | updateUserFlag | published root field | no | unverified |
| `SetHasDismissedMoveToCreditCallout` | mutation | $userId: ID! | updateUserFlag | published root field | no | unverified |
| `SetHasPostponedMoveToCredit` | mutation | $userId: ID! | updateUserFlag | published root field | no | unverified |
| `SetHasSeenCounteroffer` | mutation | $userId: ID! | updateUserFlag | published root field | no | unverified |
| `SetMemberNotWelcomedFlag` | mutation | $userId: ID! | updateUserFlag | published root field | no | unverified |
| `SetMemberWelcomedFlag` | mutation | $userId: ID! | updateUserFlag | published root field | no | unverified |
| `SetSkippedFirstTransferFlag` | mutation | $familyId: ID! | updateFamilyFlag | not in published docs (updateFamilyFlag) | no | unverified |
| `StartChatThread` | mutation | $input: StartChatThreadInput! | startChatThread | not in published docs (startChatThread) | no | unverified |
| `SubmitApplication` | mutation | $input: SubmitUserApplicationInput! | submitUserApplication | published root field | no | unverified |
| `SubmitChatSurvey` | mutation | $input: SubmitChatSurveyInput! | submitChatSurvey | not in published docs (submitChatSurvey) | no | unverified |
| `SubmitStepUp` | mutation | none | submitStepUpJob | not in published docs (submitStepUpJob) | no | unverified |
| `UpdateCreditMigrationPayees` | mutation | $payeeIds: [ID!]!, $status: CreditMigrationPayeeStatus! | updateCreditMigrationPayees | not in published docs (updateCreditMigrationPayees) | no | unverified |
| `UpdateUserProfile` | mutation | $input: UpdateUserProfileInput! | updateUserProfile | published root field | no | unverified |
| `UploadUserProfilePic` | mutation | $input: UploadProfilePicInput! | uploadProfilePic | published root field | no | unverified |
| `UpsertFamilyBeneficiary` | mutation | $input: UpsertFamilyBeneficiaryInput! | upsertFamilyBeneficiary | published root field | no | unverified |
| `UpsertUserApplication` | mutation | $input: UpsertUserApplicationInput! | upsertUserApplication | published root field | no | unverified |
| `UserReferralCode` | mutation | $input: UseReferralCodeInput! | useReferralCode | published root field | no | unverified |
| `ChatAgentGreeting` | query | none | chatAgentGreeting | not in published docs (chatAgentGreeting) | no | unverified |
| `ChatReactionEmojis` | query | none | chatReactionEmojis | not in published docs (chatReactionEmojis) | no | unverified |
| `ChatThreadListScreen` | query | $after: String | currentUser | published root field | no | unverified |
| `ChatThreadScreen` | query | $id: ID!, $before: String | node | not in published docs (node) | no | unverified |
| `FamilyAllowances` | query | none | currentUser | published root field | no | unverified |
| `FamilyMemberContactInfo` | query | none | currentUser | published root field | no | unverified |
| `InviteCrewRCodeScreen` | query | $userId: ID! | node | not in published docs (node) | no | unverified |
| `MergeAccountsScreen` | query | none | currentUser | published root field | no | unverified |
| `OnboardingReferralAcceptedScreen` | query | $referralCode: String! | receiverIncentiveProgram | not in published docs (receiverIncentiveProgram) | no | unverified |
| `SendKidsMoneyScreen` | query | none | currentUser | published root field | no | unverified |
| `SignUpFundAccount` | query | none | currentUser | published root field | no | unverified |
| `UserApplication` | query | $applicationType: UserApplicationType | currentUser | published root field | no | unverified |
