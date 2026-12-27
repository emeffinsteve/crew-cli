"""GraphQL documents this client sends to Crew.

Field selections follow the shapes the Crew web app used in December 2026.
The documents are written to match the shapes Crew's API accepts.
Operation names are the web app's names; docs.trycrew.com documents root
fields, not those client-side names. See docs/api-operations.md.

Selections omit fields this CLI does not show: account numbers, the name
on an account, account masks, children's dates of birth, and similar
identity fields.
"""

# Each operation string below is self-contained, including the fragments it uses.

SUBACCOUNT_TYPES = ["BILL", "BILL_RESERVE", "CREDIT", "CREDIT_RESERVE", "SAVINGS", "SPENDING"]

Q_CURRENT_USER = """query CurrentUser {
  currentUser {
    id
    isApplying
    isChild
    family {
      id
    }
  }
}
"""

Q_ALL_ACCOUNTS = """query AllAccounts {
  currentUser {
    ...AllAccountsUserFields
  }
}

fragment AvatarFields on User {
  id
  cardColor
  imageUrl
  displayedFirstName
}

fragment NameableUser on User {
  id
  displayedFirstName
  isChild
  ...AvatarFields
  roles {
    role
  }
}

fragment AccountFields on Account {
  id
  displayName
  isCrewAccount
  isExternalAccount
  isWireRecipientAccount
  nickname
  shouldPollBalance
  type
}

fragment AccountBalanceFields on Account {
  id
  balanceLastRefreshed
  clearedBalance
  primarySubaccount {
    id
    clearedBalance
  }
}

fragment NameableAccount on Account {
  id
  displayName
  belongsToCurrentUser
  isChildAccount
  isExternalAccount
  avatarUrl
  icon
  type
  owner {
    displayName
    avatarUrl
    avatarColor
  }
}

fragment SubaccountFields on Subaccount {
  id
  subaccountType
  name
  displayName
  targetAmount
  piggyBanked
  status
  type
  clearedBalance
  isPrimary
  note
}

fragment NameableSubaccount on Subaccount {
  id
  type
  belongsToCurrentUser
  isChildAccount
  isExternalAccount
  displayName
  avatarUrl
  icon
  piggyBanked
  isPrimary
  status
  account {
    id
  }
  owner {
    displayName
    avatarUrl
    avatarColor
  }
  primaryOwner {
    id
  }
}

fragment AllAccountsUserFields on User {
  id
  isChild
  ...NameableUser
  spendAccount {
    ...AccountFields
    ...AccountBalanceFields
    ...NameableAccount
    subaccounts {
      ...SubaccountFields
      ...NameableSubaccount
    }
    billReserve {
      id
      totalReservedAmount
      totalFundingAdjustment
      recalculating
      topUpLimit
      permittedActions {
        billReserveTopUp
      }
      settings {
        funding {
          forceFunding
          cushionDays
          subaccount {
            id
            displayName
          }
        }
      }
      stagingSubaccount {
        ...SubaccountFields
        ...NameableSubaccount
      }
    }
  }
  saveAccount {
    ...AccountFields
    ...AccountBalanceFields
    ...NameableAccount
    clearedBalance
    subaccounts {
      ...SubaccountFields
      ...NameableSubaccount
    }
  }
  family {
    id
    signerSpendAccount {
      ...AccountFields
      ...AccountBalanceFields
      ...NameableAccount
      primarySubaccount {
        ...SubaccountFields
        ...NameableSubaccount
      }
    }
    externalAccounts {
      ...AccountFields
      ...AccountBalanceFields
      ...NameableAccount
      achMaximum
    }
    parents {
      id
      firstName
      ...NameableUser
      spendAccount {
        id
        subaccounts {
          ...SubaccountFields
          ...NameableSubaccount
        }
      }
      saveAccount {
        id
        subaccounts {
          ...SubaccountFields
          ...NameableSubaccount
        }
      }
    }
    children {
      ...NameableUser
      spendAccount {
        ...AccountFields
        ...AccountBalanceFields
        ...NameableAccount
        subaccounts {
          ...SubaccountFields
          ...NameableSubaccount
        }
        primarySubaccount {
          ...NameableSubaccount
          ...SubaccountFields
        }
      }
      saveAccount {
        ...AccountFields
        ...AccountBalanceFields
        ...NameableAccount
        clearedBalance
        subaccounts {
          ...SubaccountFields
          ...NameableSubaccount
        }
      }
      scheduledAllowance {
        id
        totalAmount
        status
        destinations {
          account {
            ...NameableAccount
          }
          subaccount {
            ...SubaccountFields
            ...NameableSubaccount
          }
          amount
        }
      }
    }
  }
}
"""

Q_ACCOUNTS_TILE = """query AccountsTile($id: ID!, $types: [SubaccountType!]) {
  currentUser {
    id
    flags {
      hasSeenPocketFtux
    }
  }
  user: node(id: $id) {
    id
    ... on User {
      isChild
      userSpendConfig {
        id
        selectedSpendSubaccount {
          id
        }
      }
      spendAccount {
        id
        billReserve {
          id
          totalReservedAmount
        }
        transfersTo(first: 1) {
          total
        }
        transfersFrom(first: 1) {
          total
        }
        primarySubaccount {
          id
        }
        subaccounts(types: $types) {
          ...SubaccountFields
          ...OrganizableSubaccount
        }
        clearedBalance
      }
    }
  }
}

fragment SubaccountFields on Subaccount {
  id
  subaccountType
  name
  displayName
  targetAmount
  piggyBanked
  status
  type
  clearedBalance
  isPrimary
  note
}

fragment OrganizableSubaccount on Subaccount {
  id
  subaccountType
  displayName
  targetAmount
  piggyBanked
  clearedBalance
  isPrimary
  hidden
  account {
    id
  }
  permittedActions {
    subaccountAssignToDebitCard
  }
}
"""

Q_AUTOPILOT_OVERVIEW = """query AutopilotPlanOverview($date: Date!) {
  currentUser {
    id
    spendAccount {
      id
      permittedActions {
        billCreateBulk
      }
      billReserve {
        ...BillReserveFields
        permittedActions {
          billReserveToggleEnabled
        }
        activeFundingPlans {
          ...FundingPlanFields
        }
        allocations {
          id
          type
          monthlyTargetAmount
          amountPerYear
        }
      }
    }
  }
}

fragment BillReserveFields on BillReserve {
  id
  enabled
  estimatedNextFundingAmount
  nextFundingDate
  recalculating
  totalReservedAmount
  settings {
    funding {
      adjustForOverage
      anchorDate
      autoAdjustBillAmounts
      frequency
      frequencyInterval
      subaccount {
        id
        displayName
        clearedBalance
      }
    }
  }
  bills {
    ...BillFields
  }
  billPayments {
    currentMonth(date: $date) {
      ...BillPaymentFields
    }
    future(date: $date) {
      ...BillPaymentFields
    }
  }
  paidBillPayments(date: $date) {
    ...BillPaymentFields
  }
}

fragment BillFields on Bill {
  id
  amount
  amountPerYear
  name
  onTrackBalance
  frequency
  frequencyInterval
  anchorDate
  reservedAmount
  overageAdjustment
  fundingAdjustment
  reassignmentRule {
    id
    debitCard {
      id
      status
      frozenStatus
    }
  }
  firstUpcomingPayment(date: $date) {
    id
    expectedDate
  }
  firstLatePayment(date: $date) {
    id
    expectedDate
  }
  lastPayment(date: $date) {
    id
    expectedDate
  }
}

fragment BillPaymentFields on BillPayment {
  id
  actualAmount
  actualDate
  expectedAmount
  expectedDate
  status(date: $date)
  bill {
    id
    name
  }
}

fragment FundingPlanFields on FundingPlan {
  id
  name
  type
  amount
  amountPerYear
  fundingAmountPerEvent
  fundingAmountPerYear
  frequency
  frequencyInterval
  anchorDate
  reassignmentRule {
    id
    match
    minAmount
    maxAmount
    transactionType
  }
}
"""

Q_RESERVE_OVERVIEW = """query ReserveBalanceOverviewTile {
  currentUser {
    id
    spendAccount {
      id
      billReserve {
        id
        enabled
        recalculating
        totalFundingAdjustment
        totalReservedAmount
        cushionBalance
        cushionDaysCovered
        cushionFull
        nextFundingDate
        previousFundingDate
        projectedNsfDate
        nextFundingPlan {
          ...FundingPlanFields
          nextFundingEvent {
            ...FundingEventFields
          }
        }
        activeFundingPlans {
          ...FundingPlanFields
          fundingEvents {
            ...FundingEventFields
          }
        }
        allocations {
          id
          monthlyTargetAmount
          amountPerYear
        }
        bills {
          id
          amountPerYear
        }
        stagingSubaccount {
          id
          clearedBalance
        }
        projectedNsfPayment {
          id
          expectedAmount
          expectedDate
          bill {
            id
            name
          }
        }
        settings {
          funding {
            forceFunding
            subaccount {
              id
              displayName
            }
          }
        }
        permittedActions {
          billReserveTopUp
        }
      }
      creditReserve {
        id
        enabled
        stagingSubaccount {
          id
          clearedBalance
        }
      }
    }
  }
}

fragment FundingPlanFields on FundingPlan {
  id
  name
  type
  amount
  amountPerYear
  fundingAmountPerEvent
  fundingAmountPerYear
  frequency
  frequencyInterval
  anchorDate
  reassignmentRule {
    id
    match
    minAmount
    maxAmount
    transactionType
  }
}

fragment FundingEventFields on FundingEvent {
  id
  expectedDate
  expectedAmount
  neededAmount
  actualAmount
  expectedPaycheckAmount
  skipped
  isLate
  displayName
  cashTransaction {
    id
    amount
    occurredAt
  }
  fundingPlan {
    id
    name
  }
}
"""

Q_AUTOPILOT_PROJECTION = """query AutopilotReserveProjectionScreen {
  currentUser {
    id
    spendAccount {
      id
      billReserve {
        id
        projectedNsfDate
        nextFundingDate
        totalFundingAdjustment
        permittedActions {
          billReserveTopUp
        }
        settings {
          funding {
            adjustForOverage
            subaccount {
              id
              displayName
            }
          }
        }
        autopilotReserveProjection {
          asOfDate
          maximumBalance
          openingBalance
          lowPoint {
            balance
            date
          }
          firstNegative {
            balance
            date
          }
          rows {
            amount
            balance
            date
            events {
              amount
              name
              sourceId
              type
            }
          }
        }
      }
    }
  }
}
"""

Q_BILL_DETAILS = """query BillDetailsScreen($billId: ID!, $date: Date!) {
  bill: node(id: $billId) {
    ... on Bill {
      id
      name
      amount
      daysOverdue(date: $date)
      estimatedNextFundingAmount
      reservedAmount
      paused
      onTrackBalance
      frequency
      frequencyInterval
      anchorDate
      endDate
      status
      overageAdjustment
      fundingAdjustment
      permittedActions {
        billDelete
        billUndelete
        billUpdate
      }
      firstUpcomingPayment(date: $date) {
        id
        expectedDate
      }
      firstLatePayment(date: $date) {
        id
        expectedDate
      }
      lastPayment(date: $date) {
        id
        expectedDate
      }
      reassignmentRule {
        id
        match
        minAmount
        maxAmount
        transactionType
        debitCard {
          id
          name
          type
          frozenStatus
          status
          user {
            id
            displayedFirstName
          }
        }
      }
      billReserve {
        id
        totalReservedAmount
        totalFundingAdjustment
        bills {
          id
          amount
          anchorDate
          frequency
          frequencyInterval
        }
        settings {
          funding {
            adjustForOverage
            anchorDate
            frequency
            frequencyInterval
            subaccount {
              id
              displayName
              clearedBalance
            }
          }
        }
        permittedActions {
          billReserveTopUp
        }
      }
    }
  }
}
"""

Q_POCKET_PLAN = """query PocketPlanScreen($date: Date!) {
  currentUser {
    id
    spendAccount {
      id
      billReserve {
        id
        allocations {
          id
          nickname
          monthlyTargetAmount
          perOccurrenceAmount
          doNotExceedTarget
          frequency
          frequencyInterval
          anchorDate
          firstUpcomingPayment(date: $date) {
            id
            expectedDate
          }
          targetAccount {
            id
            displayName
          }
          targetSubaccount {
            id
            displayName
            targetAmount
            belongsToCurrentUser
            owner {
              displayName
            }
            primaryOwner {
              id
            }
          }
        }
      }
    }
  }
}
"""

Q_EXISTING_ALLOCATION = """query ExistingPocketAllocation($allocationId: ID!) {
  allocation: node(id: $allocationId) {
    ... on Allocation {
      id
      nickname
      monthlyTargetAmount
      frequency
      frequencyInterval
      anchorDate
      endDate
      doNotExceedTarget
      targetAccount {
        id
      }
      targetSubaccount {
        id
      }
    }
  }
}
"""

Q_BUDGET_INCOME = """query BudgetIncomeScreen {
  earliestUpcomingFundingDate
  currentUser {
    id
    spendAccount {
      id
      billReserve {
        id
        settings {
          funding {
            subaccount {
              id
            }
          }
        }
        bills {
          id
          amountPerYear
        }
        allocations {
          id
          monthlyTargetAmount
          amountPerYear
        }
        activeFundingPlans {
          ...FundingPlanFields
          fundingEvents {
            ...FundingEventFields
          }
        }
        paycheckFundingPlans {
          ...FundingPlanFields
        }
      }
    }
  }
}

fragment FundingPlanFields on FundingPlan {
  id
  name
  type
  amount
  amountPerYear
  fundingAmountPerEvent
  fundingAmountPerYear
  frequency
  frequencyInterval
  anchorDate
  reassignmentRule {
    id
    match
    minAmount
    maxAmount
    transactionType
  }
}

fragment FundingEventFields on FundingEvent {
  id
  expectedDate
  expectedAmount
  neededAmount
  actualAmount
  expectedPaycheckAmount
  skipped
  isLate
  displayName
  cashTransaction {
    id
    amount
    occurredAt
  }
  fundingPlan {
    id
    name
  }
}
"""

Q_PAYCHECK_DETAILS = """query PaycheckFundingPlanDetails($id: ID!) {
  fundingPlan: node(id: $id) {
    ... on FundingPlan {
      id
      name
      type
      amount
      frequency
      frequencyInterval
      anchorDate
      fundingAmountPerEvent
      account {
        id
      }
      billReserve {
        id
      }
      reassignmentRule {
        id
        match
        minAmount
        maxAmount
        transactionType
      }
      sourceSubaccount {
        id
      }
      sourceAccount {
        id
      }
      permittedActions {
        fundingPlanUpdate
        fundingPlanDelete
      }
    }
  }
}
"""

Q_ACTIVITY_LIST = """query ActivityList($accountId: ID!, $cursor: String, $pageSize: Int = 50, $searchFilters: CashTransactionFilter, $skipEarmarkSwap: Boolean = false, $sort: CashTransactionSort) {
  account: node(id: $accountId) {
    ... on Account {
      id
      type
      clearedBalance
      overallBalance
      primarySubaccount {
        id
      }
      cashTransactions(first: $pageSize, after: $cursor, searchFilters: $searchFilters, skipEarmarkSwap: $skipEarmarkSwap, sort: $sort) {
        pageInfo {
          hasNextPage
          endCursor
        }
        edges {
          node {
            ...RecentActivityCashTransaction
            clearedAt
            accountClearedRunningTotal
            subaccount {
              id
              account {
                id
                type
              }
            }
            debitCard {
              id
              name
              type
              user {
                id
                displayedFirstName
              }
            }
          }
        }
      }
      pendingCheckDeposits {
        ...PendingCheckDepositFields
      }
    }
  }
}

fragment NameableAccount on Account {
  id
  displayName
  belongsToCurrentUser
  isChildAccount
  isExternalAccount
  avatarUrl
  icon
  type
  owner {
    displayName
    avatarUrl
    avatarColor
  }
}

fragment NameableSubaccount on Subaccount {
  id
  type
  belongsToCurrentUser
  isChildAccount
  isExternalAccount
  displayName
  avatarUrl
  icon
  piggyBanked
  isPrimary
  status
  account {
    id
  }
  owner {
    displayName
    avatarUrl
    avatarColor
  }
  primaryOwner {
    id
  }
}

fragment NameableCashTransaction on CashTransaction {
  __typename
  id
  amount
  memo
  externalMemo
  avatarFallbackColor
  imageUrl
  matchingName
  title
  description
  type
  isHiddenGift
  account {
    ...NameableAccount
  }
  subaccount {
    ...NameableSubaccount
  }
}

fragment RelatedTransactions on CashTransaction {
  id
  status
  occurredAt
  relatedTransactions {
    id
    occurredAt
  }
  transfer {
    id
    type
    status
    scheduledSettlement
  }
}

fragment RecentActivityCashTransaction on CashTransaction {
  id
  amount
  currencyCode
  receiptImageUrl
  receiptFileType
  memo
  externalMemo
  avatarFallbackColor
  occurredAt
  status
  type
  isSplit
  accountOverallRunningTotal
  subaccountRunningTotal
  ruleSuggestionString
  ...NameableCashTransaction
  ...RelatedTransactions
  permittedActions {
    cashTransactionReassign
  }
  subaccount {
    id
    clearedBalance
    displayName
  }
  checkDeposit {
    id
    manualHold {
      id
      expiresAt
      releasedAt
    }
  }
}

fragment PendingCheckDepositFields on CheckDeposit {
  id
  amount
  subaccount {
    id
  }
}
"""

Q_ACTIVITY_DETAIL = """query ActivityDetail($activityId: ID!) {
  currentUser {
    id
    displayedFirstName
    family {
      id
      parents {
        id
        displayedFirstName
      }
    }
    spendAccount {
      id
      billReserve {
        id
        bills {
          id
        }
        paycheckFundingPlans {
          id
        }
      }
    }
  }
  cashTransaction: node(id: $activityId) {
    ... on CashTransaction {
      ...CashTransactionActivity
      ...ReassignableCashTransaction
    }
  }
}

fragment CashTransactionFields on CashTransaction {
  id
  amount
  avatarFallbackColor
  isHiddenGift
  currencyCode
  memo
  externalMemo
  imageUrl
  receiptImageUrl
  receiptFileType
  isSplit
  note
  occurredAt
  matchingName
  ruleSuggestionString
  status
  title
  type
}

fragment NameableAccount on Account {
  id
  displayName
  belongsToCurrentUser
  isChildAccount
  isExternalAccount
  avatarUrl
  icon
  type
  owner {
    displayName
    avatarUrl
    avatarColor
  }
}

fragment NameableSubaccount on Subaccount {
  id
  type
  belongsToCurrentUser
  isChildAccount
  isExternalAccount
  displayName
  avatarUrl
  icon
  piggyBanked
  isPrimary
  status
  account {
    id
  }
  owner {
    displayName
    avatarUrl
    avatarColor
  }
  primaryOwner {
    id
  }
}

fragment NameableCashTransaction on CashTransaction {
  __typename
  id
  amount
  memo
  externalMemo
  avatarFallbackColor
  imageUrl
  matchingName
  title
  description
  type
  isHiddenGift
  account {
    ...NameableAccount
  }
  subaccount {
    ...NameableSubaccount
  }
}

fragment RelatedTransactions on CashTransaction {
  id
  status
  occurredAt
  relatedTransactions {
    id
    occurredAt
  }
  transfer {
    id
    type
    status
    scheduledSettlement
  }
}

fragment TransferFields on Transfer {
  id
  amount
  formattedErrorCode
  isCancellable
  memo
  occurredAt
  scheduledSettlement
  status
  type
  accountFrom {
    ...NameableAccount
  }
  accountTo {
    ...NameableAccount
  }
  subaccountFrom {
    ...NameableSubaccount
  }
  subaccountTo {
    ...NameableSubaccount
  }
  permittedActions {
    transferCancel
    transferReassign
    transferUpdate
  }
}

fragment SubaccountFields on Subaccount {
  id
  subaccountType
  name
  displayName
  targetAmount
  piggyBanked
  status
  type
  clearedBalance
  isPrimary
  note
}

fragment CashTransactionActivity on CashTransaction {
  ...CashTransactionFields
  ...NameableCashTransaction
  ...RelatedTransactions
  giftBuyer {
    id
    displayedFirstName
  }
  clearedAt
  originalAmount {
    amount
    currency
  }
  originalCheckDepositTransaction {
    id
  }
  checkDeposit {
    id
    manualHold {
      id
      status
      expiresAt
    }
  }
  isMarkedAsBill
  bill {
    id
    name
  }
  isMarkedAsPaycheck
  fundingEvent {
    id
    fundingPlan {
      id
      name
    }
  }
  account {
    id
    type
    subaccounts {
      id
      belongsToCurrentUser
      clearedBalance
      displayName
      isExternalAccount
      type
      owner {
        displayName
      }
    }
  }
  merchantCity
  merchantCountry
  merchantName
  merchantState
  debitCard {
    id
    name
    type
    formFactor
    user {
      id
      displayedFirstName
    }
  }
  transfer {
    ...TransferFields
    accountTo {
      id
      primaryOwner {
        id
        displayedFirstName
      }
    }
  }
  initiatedBy {
    id
    displayedFirstName
  }
  subaccount {
    id
    displayName
  }
  dispute {
    id
    status
  }
  permittedActions {
    cashTransactionUpdate
    cashTransactionReassign
    cashTransactionReassignToBill
    cashTransactionReassignToPaycheck
    cashTransactionSplit
    cashTransactionUnsplit
    cashTransactionUndo
    cashTransactionSuggestEnrichment
    cashTransactionUploadReceipt
    cashTransactionDeleteReceipt
    cashTransactionUnmarkGift
    disputeCreate
  }
}

fragment ReassignableCashTransaction on CashTransaction {
  id
  amount
  isSplit
  isPrimaryInSplit
  matchingName
  ruleSuggestionString
  bill {
    id
    status
  }
  fundingEvent {
    id
    fundingPlan {
      id
    }
  }
  subaccount {
    id
    subaccountType
  }
  account {
    id
    clearedBalance
    subaccounts {
      ...SubaccountFields
      belongsToCurrentUser
      isExternalAccount
      owner {
        displayName
      }
    }
    reassignmentRules {
      id
      match
    }
  }
  splitTransactions {
    id
    isPrimaryInSplit
    subaccount {
      id
      displayName
    }
  }
  transfer {
    id
    subaccountFrom {
      id
    }
    subaccountTo {
      id
    }
  }
  permittedActions {
    cashTransactionReassign
    cashTransactionReassignToBill
    cashTransactionReassignToPaycheck
    cashTransactionSplit
    cashTransactionUnsplit
  }
}
"""

Q_TRANSFER_SCREEN = """query TransferScreen {
  currentUser {
    id
    family {
      id
      signerSpendAccount {
        ...AccountTransferFields
        subaccounts {
          ...SubaccountTransferFields
        }
      }
      externalAccounts {
        ...AccountTransferFields
      }
      children {
        id
        ...AvatarFields
        scheduledAllowance {
          ...ScheduledAllowanceFields
        }
        spendAccount {
          ...AccountTransferFields
          primarySubaccount {
            id
          }
          subaccounts {
            ...SubaccountTransferFields
          }
        }
      }
    }
  }
}

fragment NameableAccount on Account {
  id
  displayName
  belongsToCurrentUser
  isChildAccount
  isExternalAccount
  avatarUrl
  icon
  type
  owner {
    displayName
    avatarUrl
    avatarColor
  }
}

fragment AccountTransferFields on Account {
  id
  displayName
  belongsToCurrentUser
  owner {
    displayName
  }
  achMaximum
  balanceLastRefreshed
  clearedBalance
  isExternalAccount
  type
}

fragment SubaccountTransferFields on Subaccount {
  id
  displayName
  belongsToCurrentUser
  owner {
    displayName
  }
  clearedBalance
  isExternalAccount
  piggyBanked
  type
  account {
    id
    clearedBalance
  }
}

fragment AvatarFields on User {
  id
  cardColor
  imageUrl
  displayedFirstName
}

fragment ScheduledAllowanceFields on ScheduledTransfer {
  id
  totalAmount
  status
  frequency
  dayOfWeek
  weekCadence
  dayOfMonth
  monthCadence
  nextTransferDate
  destinations {
    account {
      ...NameableAccount
    }
    subaccount {
      id
      name
      displayName
    }
    amount
  }
}
"""

M_PAY_EXTRA = """mutation CreateUnscheduledBillPayment($input: CreateUnscheduledBillPaymentInput!, $date: Date!) {
  createUnscheduledBillPayment(input: $input) {
    result {
      ...BillPaymentFields
      cashTransaction {
        id
        subaccount {
          id
          displayName
        }
      }
    }
  }
}

fragment BillPaymentFields on BillPayment {
  id
  actualAmount
  actualDate
  expectedAmount
  expectedDate
  status(date: $date)
  bill {
    id
    name
  }
}
"""

M_PAY_OCCURRENCE = """mutation AssignTransactionToBillPaymentByDate($input: AssignTransactionToBillPaymentByDateInput!, $date: Date!) {
  assignTransactionToBillPaymentByDate(input: $input) {
    result {
      ...BillPaymentFields
      cashTransaction {
        id
        subaccount {
          id
          displayName
        }
      }
      bill {
        id
        firstLatePayment(date: $date) {
          id
          fundedAmount
          expectedDate
        }
        firstUpcomingPayment(date: $date) {
          id
          fundedAmount
          expectedDate
        }
      }
    }
  }
}

fragment BillPaymentFields on BillPayment {
  id
  actualAmount
  actualDate
  expectedAmount
  expectedDate
  status(date: $date)
  bill {
    id
    name
  }
}
"""

M_UNASSIGN = """mutation UnassignTransactionFromBill($input: UnassignTransactionFromBillInput!) {
  unassignTransactionFromBill(input: $input) {
    result {
      id
      subaccount {
        id
        displayName
      }
      bill {
        id
      }
    }
  }
}
"""

M_DELETE_BILL = """mutation ArchiveBill($input: DeleteBillInput!) {
  deleteBill(input: $input) {
    result {
      id
    }
  }
}
"""

M_CREATE_BILL = """mutation CreateBill($input: CreateBillInput!) {
  createBill(input: $input) {
    result {
      id
      name
      amount
      reservedAmount
      paused
      frequency
      frequencyInterval
      anchorDate
      endDate
      reassignmentRule {
        id
        match
        minAmount
        maxAmount
      }
    }
  }
}
"""

M_UPDATE_BILL = """mutation UpdateBill($input: UpdateBillInput!) {
  updateBill(input: $input) {
    result {
      id
      name
      amount
      reservedAmount
      paused
      frequency
      frequencyInterval
      anchorDate
      endDate
      reassignmentRule {
        id
        match
        minAmount
        maxAmount
      }
    }
  }
}
"""

M_TRANSFER = """mutation InitiateTransferRuth($input: InitiateTransferInput!) {
  initiateTransfer(input: $input) {
    result {
      id
      amount
      memo
      family {
        id
        hasFunded
      }
      accountFrom {
        id
        ...AccountBalanceFields
        transfersFrom(first: 1) {
          total
        }
        subaccounts {
          id
          clearedBalance
        }
      }
      accountTo {
        id
        ...AccountBalanceFields
        transfersTo(first: 1) {
          total
        }
        subaccounts {
          id
          clearedBalance
        }
      }
    }
  }
}

fragment AccountBalanceFields on Account {
  id
  balanceLastRefreshed
  clearedBalance
  primarySubaccount {
    id
    clearedBalance
  }
}
"""

M_PLAN_CREATE = """mutation CreatePocketAllocation($input: CreateAllocationInput!) {
  createAllocation(input: $input) {
    result {
      id
      nickname
      monthlyTargetAmount
      frequency
      frequencyInterval
      anchorDate
      endDate
      doNotExceedTarget
      targetAccount {
        id
      }
      targetSubaccount {
        id
      }
    }
  }
}
"""

M_PLAN_UPDATE = """mutation UpdatePocketAllocation($input: UpdateAllocationInput!) {
  updateAllocation(input: $input) {
    result {
      id
      nickname
      monthlyTargetAmount
      frequency
      frequencyInterval
      anchorDate
      endDate
      doNotExceedTarget
      targetAccount {
        id
      }
      targetSubaccount {
        id
      }
    }
  }
}
"""

M_PLAN_DELETE = """mutation DeletePocketAllocation($input: DeleteAllocationInput!) {
  deleteAllocation(input: $input) {
    result {
      id
    }
  }
}
"""



# ---------------------------------------------------------------- cards
_CARD_FIELDS = """
      id
      name
      lastFour
      status
      frozenStatus
      formFactor
      type
      expirationDate
      note
      monthlyLimit
      cancelAfter
      account {
        id
        displayName
        mask
        type
      }
      subaccount {
        id
        name
        displayName
      }
      bills {
        id
        name
        amount
        frequency
        frequencyInterval
        anchorDate
      }
      user {
        id
        firstName
      }
"""

Q_CARDS = """query CardsList {
  currentUser {
    id
    debitCards {%s    }
    virtualDebitCards {%s    }
    activePhysicalDebitCard: activePhysicalCard(type: DEBIT) {%s    }
    activePhysicalCreditCard: activePhysicalCard(type: CREDIT) {%s    }
  }
}
""" % ((_CARD_FIELDS,) * 4)

M_ATTACH_CARD_TO_BILL = """mutation AttachVirtualDebitCardToBill($input: AttachVirtualDebitCardToBillInput!) {
  attachVirtualDebitCardToBill(input: $input) {
    result {
      id
      name
      reassignmentRule {
        id
        debitCard {
          id
          name
          lastFour
          status
          frozenStatus
        }
      }
    }
  }
}
"""

M_CANCEL_CARD = """mutation CancelDebitCard($input: CancelDebitCardInput!) {
  cancelDebitCard(input: $input) {
    result {
      id
      name
      lastFour
      status
      frozenStatus
    }
  }
}
"""

M_UPDATE_VIRTUAL_CARD = """mutation UpdateVirtualDebitCard($input: UpdateVirtualDebitCardInput!) {
  updateVirtualDebitCard(input: $input) {
    result {
      id
      name
      lastFour
      status
      subaccount {
        id
        name
        displayName
      }
    }
  }
}
"""

# ---------------------------------------------------------------------------
# Transaction receipts.
#
# PROVENANCE: UploadCashTransactionReceipt and DeleteCashTransactionReceipt are
# reverse-engineered, undocumented web-app mutations. They were captured from the
# app.trycrew.com JavaScript bundle and are NOT in the published docs at
# docs.trycrew.com. Re-check them against the live web bundle on every release.
#
# UploadCashTransactionReceiptInput (from the web app): cashTransactionId: ID!,
# receiptImage: Upload!  (the file itself, sent as multipart/form-data).
# DeleteCashTransactionReceiptInput (from the web app): cashTransactionId: ID!
# The web app's receipt picker accepts image/jpeg, image/png and application/pdf,
# and refuses PDFs over 10 MB.
# ---------------------------------------------------------------------------

M_UPLOAD_RECEIPT = """mutation UploadCashTransactionReceipt($input: UploadCashTransactionReceiptInput!) {
  uploadCashTransactionReceipt(input: $input) {
    result {
      id
      receiptImageUrl
      receiptFileType
    }
  }
}"""

M_DELETE_RECEIPT = """mutation DeleteCashTransactionReceipt($input: DeleteCashTransactionReceiptInput!) {
  deleteCashTransactionReceipt(input: $input) {
    result {
      id
      receiptImageUrl
      receiptFileType
    }
  }
}"""
