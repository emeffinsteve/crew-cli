"""Offline tests: the HTTP transport is mocked; no network, no credentials.

Fixtures are fictional (Groceries, Electric Co, $123.45). They are not a
real Crew household.
"""
import base64
import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from crewcli import cli, client as C, ops, store  # noqa: E402


def mkid(kind, n):
    return base64.b64encode(f"{kind}:00000000-0000-0000-0000-{n:012d}".encode()).decode()


A1, A2, A3 = mkid("Account", 1), mkid("Account", 2), mkid("Account", 3)
CHK, AUTO, GROC, VAC = (mkid("Subaccount", i) for i in (1, 2, 3, 4))
GIFT1, GIFT2, BILLPK = mkid("Subaccount", 5), mkid("Subaccount", 6), mkid("Subaccount", 7)
RILEY_SAVE = mkid("Subaccount", 8)
B_ELEC, B_NET, B_WATER, B_NET2 = (mkid("Bill", i) for i in (1, 2, 3, 4))
TXN1, TXN2 = mkid("CashTransaction", 1), mkid("CashTransaction", 2)
C_BILLS, C_SPEND, C_OLD, C_PHYS, C_DEAD, C_DUP, C_NEW = (mkid("DebitCard", i) for i in range(1, 8))
ALLOC_GROC, ALLOC_VAC, FP1 = mkid("Allocation", 1), mkid("Allocation", 2), mkid("FundingPlan", 1)


class Resp(C.Response):
    pass


def ok(data, token=None, status=200):
    h = {"authorization": "Bearer " + token} if token else {}
    return C.Response(status, h, json.dumps({"data": data}))


class Fake:
    """Routes by operationName / URL; records every call."""

    def __init__(self):
        self.calls = []
        self.rotate = None
        self.status_override = None
        self.txn_bill = None  # what the pre-flight check sees
        self.fail_ops = set()
        self.single_factor = False

    def post(self, url, headers, body, timeout=30):
        payload = json.loads(body)
        self.calls.append({"url": url, "headers": headers, "payload": payload})
        if self.status_override:
            return C.Response(self.status_override, {}, '{"errors":[{"message":"nope"}]}')
        if url.endswith("/auth/send_sms_otp"):
            return C.Response(200, {}, json.dumps({"phone_id": "phone-example-1"}))
        if url.endswith("/auth/auth_sms_otp"):
            return C.Response(200, {"authorization": "Bearer SMSTOKEN"},
                              json.dumps({"email": "y***@example.com", "isSingleFactor": self.single_factor}))
        if url.endswith("/auth/send_email_otp"):
            assert headers["Authorization"] == "Bearer SMSTOKEN"
            return C.Response(200, {"authorization": "Bearer EMAILSTEP"}, json.dumps({"email_id": "email-example-1"}))
        if url.endswith("/auth/auth_email_otp"):
            assert headers["Authorization"] == "Bearer EMAILSTEP"
            return C.Response(200, {"authorization": "Bearer FINALTOKEN"}, "{}")
        op = payload.get("operationName")
        if op in self.fail_ops:
            return C.Response(200, {}, json.dumps({"errors": [{"message": f"Cannot query field on {op}"}]}))
        fn = getattr(self, "op_" + (op or "none"), None)
        if fn is None:
            return C.Response(200, {}, json.dumps({"errors": [{"message": "unknown op " + str(op)}]}))
        r = fn(payload["variables"])
        if self.rotate:
            r.headers["authorization"] = "Bearer " + self.rotate
        return r


    # ---- fixtures
    def _sub(self, i, n, t, bal, primary=False):
        return {"id": i, "name": n, "displayName": n, "subaccountType": t, "type": t,
                "isPrimary": primary, "status": "ACTIVATED", "hidden": False,
                "clearedBalance": bal, "targetAmount": None,
                "owner": {"displayName": "Casey Example"}}

    def _subs(self, include_bill=False):
        rows = [self._sub(CHK, "Checking", "SPENDING", -1234, True),
                self._sub(AUTO, "Autopilot Funding", "SPENDING", -2500),
                self._sub(GROC, "Groceries", "SPENDING", 8000),
                self._sub(VAC, "Vacation", "SPENDING", 30),
                self._sub(GIFT1, "Gift Savings", "SAVINGS", 1000),
                self._sub(GIFT2, "Gift Cards", "SAVINGS", 500)]
        if include_bill:
            rows.append(self._sub(BILLPK, "Utilities", "BILL", 12345))
        return rows

    def op_CurrentUser(self, v):
        return ok({"currentUser": {"id": "u1", "isApplying": False, "isChild": False, "family": {"id": "f"}}})

    def op_AllAccounts(self, v):
        return ok({"currentUser": {
            "id": "u1", "isChild": False,
            "spendAccount": {
                "id": A1, "displayName": "Household Checking", "type": "SPEND",
                "clearedBalance": 123456, "isExternalAccount": False,
                "primarySubaccount": {"id": CHK, "displayName": "Checking", "clearedBalance": -1234, "isPrimary": True},
                "subaccounts": self._subs(False),
                "billReserve": {"id": "br", "totalReservedAmount": 100000, "topUpLimit": 50000,
                                "recalculating": False,
                                "settings": {"funding": {"forceFunding": False, "cushionDays": 5,
                                                         "subaccount": {"id": AUTO, "displayName": "Autopilot Funding"}}},
                                "stagingSubaccount": self._sub("st", "Reserve", "BILL_RESERVE", 100000)},
            },
            "saveAccount": None,
            "family": {"id": "f", "signerSpendAccount": None, "externalAccounts": [], "children": [],
                       "parents": [{"id": "p2", "displayedFirstName": "Riley Example", "firstName": "Riley Example",
                                    "spendAccount": None,
                                    "saveAccount": {"id": A3, "displayName": "Riley Example Savings",
                                                    "type": "SAVE", "clearedBalance": 100000,
                                                    "belongsToCurrentUser": False,
                                                    "subaccounts": [self._sub(RILEY_SAVE, "Riley Savings", "SAVINGS", 100000)]}}]},
        }})

    def op_AccountsTile(self, v):
        return ok({"currentUser": {"id": "u1", "flags": {"hasSeenPocketFtux": True}},
                   "user": {"id": "u1", "isChild": False,
                            "spendAccount": {"id": A1, "displayName": "Household Checking", "type": "SPEND",
                                             "clearedBalance": 123456,
                                             "primarySubaccount": {"id": CHK},
                                             "subaccounts": self._subs(True),
                                             "billReserve": {"id": "br", "totalReservedAmount": 100000}}}})

    def _bills(self):
        def b(i, n, amt, due, late=None, rule=None):
            return {"id": i, "name": n, "amount": amt, "amountPerYear": amt * 12, "status": "ACTIVATED",
                    "frequency": "MONTHLY", "frequencyInterval": 1, "anchorDate": due, "endDate": None,
                    "reservedAmount": 5000, "onTrackBalance": 0, "overageAdjustment": 0, "fundingAdjustment": 0,
                    "firstUpcomingPayment": {"id": "bp-" + n, "expectedDate": due},
                    "firstLatePayment": late, "lastPayment": None, "reassignmentRule": rule}
        return [
            b(B_ELEC, "Electric Co", 12345, "2030-01-15"),
            b(B_NET, "Internet Co", 8000, "2030-01-20",
              rule={"id": "r1", "match": "internet co", "minAmount": 2000, "maxAmount": 20000,
                    "transactionType": "CARD", "debitCard": None}),
            b(B_WATER, "Water Utility", 4500, "2030-01-22",
              late={"id": "l", "expectedDate": "2030-01-03"}),
            b(B_NET2, "Internet Co Plus", 1000, "2030-01-28"),
        ]

    def op_AutopilotPlanOverview(self, v):
        # January 2030. Reserve funding is WEEKLY on Wednesday: 2030-01-02 then 2030-01-09.
        return ok({"currentUser": {"id": "u1", "spendAccount": {"id": A1, "permittedActions": {"billCreateBulk": True},
            "billReserve": {
                "id": "br", "enabled": True, "recalculating": False, "totalReservedAmount": 100000,
                "estimatedNextFundingAmount": 80000, "nextFundingDate": "2030-01-09",
                "settings": {"funding": {"adjustForOverage": True, "anchorDate": "2030-01-02",
                                         "autoAdjustBillAmounts": False, "frequency": "WEEKLY", "frequencyInterval": 1,
                                         "subaccount": {"id": AUTO, "displayName": "Autopilot Funding",
                                                        "clearedBalance": -2500}}},
                "bills": self._bills(),
                "billPayments": {"currentMonth": [
                    {"id": "bp-water", "expectedDate": "2030-01-03", "expectedAmount": 4500, "status": "OVERDUE",
                     "bill": {"id": B_WATER, "name": "Water Utility"}}], "future": []},
                "paidBillPayments": [],
                "activeFundingPlans": [{"id": FP1, "name": "Paycheck", "type": "PAYCHECK", "amount": 200000,
                                        "frequency": "BIMONTHLY", "frequencyInterval": 1, "anchorDate": "2030-01-09",
                                        "fundingAmountPerEvent": 100000, "amountPerYear": 2400000,
                                        "reassignmentRule": None}],
                "allocations": [{"id": ALLOC_GROC, "type": "POCKET", "monthlyTargetAmount": 10000, "amountPerYear": 360000},
                                {"id": ALLOC_VAC, "type": "POCKET", "monthlyTargetAmount": 80000, "amountPerYear": 960000}],
            }}}})

    def op_ReserveBalanceOverviewTile(self, v):
        return ok({"currentUser": {"id": "u1", "spendAccount": {"id": A1, "billReserve": {
            "id": "br", "enabled": True, "recalculating": False, "totalFundingAdjustment": 0,
            "totalReservedAmount": 100000, "cushionBalance": 0, "cushionDaysCovered": 0, "cushionFull": False,
            "nextFundingDate": "2030-01-09", "previousFundingDate": "2030-01-02",
            "projectedNsfDate": "2030-01-18", "projectedNsfPayment": None,
            "nextFundingPlan": None, "activeFundingPlans": [],
            "allocations": [], "bills": [],
            "stagingSubaccount": {"id": "st", "clearedBalance": 100000},
            "settings": {"funding": {"forceFunding": False, "subaccount": {"id": AUTO, "displayName": "Autopilot Funding"}}},
            "permittedActions": {"billReserveTopUp": True},
        }, "creditReserve": None}}})

    def op_AutopilotReserveProjectionScreen(self, v):
        return ok({"currentUser": {"id": "u1", "spendAccount": {"id": A1, "billReserve": {
            "id": "br", "projectedNsfDate": "2030-01-18", "nextFundingDate": "2030-01-09",
            "totalFundingAdjustment": 0, "permittedActions": {"billReserveTopUp": True},
            "settings": {"funding": {"adjustForOverage": True, "subaccount": {"id": AUTO, "displayName": "Autopilot Funding"}}},
            "autopilotReserveProjection": {
                "asOfDate": "2030-01-06", "openingBalance": 100000, "maximumBalance": 600000,
                "firstNegative": {"date": "2030-01-18", "balance": -12000},
                "lowPoint": {"date": "2030-01-18", "balance": -12000},
                "rows": [{"date": "2030-01-15", "amount": -12345, "balance": 87655,
                          "events": [{"name": "Electric Co", "amount": -12345, "type": "BILL", "sourceId": B_ELEC}]}],
            }}}}})

    def op_BillDetailsScreen(self, v):
        bills = {b["id"]: b for b in self._bills()}
        b = bills.get(v["billId"]) or {"id": v["billId"], "name": "?", "reassignmentRule": None}
        return ok({"bill": {**b, "daysOverdue": 0, "paused": False, "status": "ACTIVATED",
                            "permittedActions": {"billDelete": True, "billUndelete": False, "billUpdate": True},
                            "billReserve": {"id": "br"}}})

    def op_ActivityList(self, v):
        self.last_txn_vars = v
        def node(i, d, amt, title):
            return {"id": i, "amount": amt, "title": title, "memo": None, "status": "CLEARED", "type": "CARD",
                    "occurredAt": d, "clearedAt": d, "subaccount": {"id": GROC, "displayName": "Groceries"}}
        if v.get("cursor") is None:
            return ok({"account": {"id": A1, "type": "SPEND", "clearedBalance": 123456, "overallBalance": 123456,
                                    "primarySubaccount": {"id": CHK},
                                    "cashTransactions": {"pageInfo": {"hasNextPage": True, "endCursor": "c1"},
                                                         "edges": [{"node": node(TXN1, "2030-01-04T10:00:00Z", -4000, "Corner Market")},
                                                                   {"node": node(TXN2, "2030-01-03T10:00:00Z", -2500, "City Transit")}]},
                                    "pendingCheckDeposits": []}})
        return ok({"account": {"id": A1, "cashTransactions": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "edges": [{"node": node(mkid("CashTransaction", 3), "2030-01-01T10:00:00Z", -999, "Example Cafe")}]},
            "pendingCheckDeposits": []}})

    def op_ActivityDetail(self, v):
        return ok({"currentUser": {"id": "u1", "spendAccount": {"id": A1, "billReserve": {"id": "br", "bills": [], "paycheckFundingPlans": []}}},
                   "cashTransaction": {"id": v["activityId"], "amount": -5000, "title": "x", "occurredAt": "2030-01-01",
                                       "status": "CLEARED", "isMarkedAsBill": bool(self.txn_bill), "bill": self.txn_bill,
                                       "subaccount": None}})

    def op_TransferScreen(self, v):
        return ok({"currentUser": {"id": "u1", "family": {"id": "f", "signerSpendAccount": None,
                                                           "externalAccounts": [], "children": []}}})

    def op_InitiateTransferRuth(self, v):
        i = v["input"]
        return ok({"initiateTransfer": {"result": {
            "id": mkid("Transfer", 1), "amount": i["amount"], "memo": i.get("memo"),
            "family": {"id": "f", "hasFunded": True},
            "accountFrom": {"id": i["accountFromId"], "clearedBalance": 0, "subaccounts": []},
            "accountTo": {"id": i["accountToId"], "clearedBalance": 0, "subaccounts": []}}}})

    def op_CreateUnscheduledBillPayment(self, v):
        return ok({"createUnscheduledBillPayment": {"result": {
            "id": "bp1", "expectedDate": None, "expectedAmount": None, "actualAmount": 5000,
            "actualDate": "2030-01-01", "status": "PAID", "skipped": False,
            "bill": {"id": v["input"]["billId"], "name": "Electric Co"},
            "cashTransaction": {"id": v["input"]["cashTransactionId"], "subaccount": {"id": GROC, "displayName": "Groceries"}}}}})

    def op_AssignTransactionToBillPaymentByDate(self, v):
        return ok({"assignTransactionToBillPaymentByDate": {"result": {
            "id": "bp-occ", "expectedDate": v["input"]["expectedDate"], "expectedAmount": 12345,
            "actualAmount": 12345, "actualDate": v["input"]["expectedDate"], "status": "PAID",
            "bill": {"id": v["input"]["billId"], "name": "Electric Co",
                     "firstLatePayment": None, "firstUpcomingPayment": {"id": "u", "fundedAmount": 12345,
                                                                        "expectedDate": v["input"]["expectedDate"]}},
            "cashTransaction": {"id": v["input"]["cashTransactionId"], "subaccount": {"id": GROC, "displayName": "Groceries"}}}}})

    def op_UnassignTransactionFromBill(self, v):
        return ok({"unassignTransactionFromBill": {"result": {
            "id": v["input"]["cashTransactionId"], "subaccount": {"id": GROC, "displayName": "Groceries"},
            "bill": None}}})

    def op_UpdateBill(self, v):
        return ok({"updateBill": {"result": {"id": v["input"]["billId"], "name": "Internet Co",
                                             "amount": 8000, "reassignmentRule": v["input"].get("reassignmentRule")}}})

    def op_CreateBill(self, v):
        i = v["input"]
        return ok({"createBill": {"result": {
            "id": mkid("Bill", 99), "name": i["name"], "amount": i["amount"], "reservedAmount": 0,
            "paused": False, "frequency": i["frequency"], "frequencyInterval": i["frequencyInterval"],
            "anchorDate": i["anchorDate"], "endDate": i.get("endDate"),
            "reassignmentRule": {"id": "rr", **i["reassignmentRule"]}}}})

    # ---- cards
    def _card(self, i, name, last4, status="ACTIVATED", ctype="DEBIT", ff="VIRTUAL", pocket=None, bills=()):
        return {"id": i, "name": name, "lastFour": last4, "status": status, "frozenStatus": "UNFROZEN",
                "formFactor": ff, "type": ctype, "expirationDate": "01/31", "note": None, "monthlyLimit": None,
                "cancelAfter": None, "account": {"id": A1, "displayName": "Household Checking", "mask": "0001", "type": "SPEND"},
                "subaccount": ({"id": pocket[0], "name": pocket[1], "displayName": pocket[1]} if pocket else None),
                "bills": [{"id": b[0], "name": b[1], "amount": 100, "frequency": "MONTHLY",
                           "frequencyInterval": 1, "anchorDate": "2030-01-15"} for b in bills],
                "user": {"id": "u1", "firstName": "Casey"}}

    def op_CardsList(self, v):
        bills_card = self._card(C_BILLS, "Core Bills", "1111", ctype="CREDIT", pocket=(GROC, "Groceries"),
                                bills=[(B_ELEC, "Electric Co")])
        spend = self._card(C_SPEND, "Spending", "2222", pocket=(CHK, "Checking"))
        old = self._card(C_OLD, "Old Gym", "3333", pocket=(VAC, "Vacation"))
        phys = self._card(C_PHYS, None, "4444", ff="PHYSICAL")
        dead = self._card(C_DEAD, "Retired", "5555", status="DEACTIVATED")
        cards = getattr(self, "cards_override", None)
        listed = cards if cards is not None else [bills_card, spend, old, dead]
        return ok({"currentUser": {"id": "u1", "debitCards": [phys, spend], "virtualDebitCards": listed,
                                   "activePhysicalDebitCard": phys, "activePhysicalCreditCard": None}})

    def op_AttachVirtualDebitCardToBill(self, v):
        i = v["input"]
        card = {"id": i["debitCardId"], "name": "Core Bills", "lastFour": "1111", "status": "ACTIVATED",
                "frozenStatus": "UNFROZEN"}
        return ok({"attachVirtualDebitCardToBill": {"result": {
            "id": i["billId"], "name": "Internet Co", "reassignmentRule": {"id": "r1", "debitCard": card}}}})

    def op_CancelDebitCard(self, v):
        return ok({"cancelDebitCard": {"result": {"id": v["input"]["debitCardId"], "name": "Old Gym",
                                                  "lastFour": "3333", "status": "DEACTIVATING",
                                                  "frozenStatus": "UNFROZEN"}}})

    def op_UpdateVirtualDebitCard(self, v):
        i = v["input"]
        return ok({"updateVirtualDebitCard": {"result": {
            "id": i["debitCardId"], "name": "Old Gym", "lastFour": "3333", "status": "ACTIVATED",
            "subaccount": {"id": i["subaccountId"], "name": "Groceries", "displayName": "Groceries"}}}})

    def op_ArchiveBill(self, v):
        return ok({"deleteBill": {"result": {"id": v["input"]["billId"]}}})

    def _alloc(self, aid, pocket_id, pocket, monthly, freq="WEEKLY", interval=1, anchor="2030-01-02",
               do_not_exceed=True, per=None, nick=None):
        return {"id": aid, "nickname": nick, "monthlyTargetAmount": monthly, "perOccurrenceAmount": per,
                "doNotExceedTarget": do_not_exceed, "frequency": freq, "frequencyInterval": interval,
                "anchorDate": anchor, "endDate": None,
                "firstUpcomingPayment": {"id": "ap-" + pocket, "expectedDate": "2030-01-09"},
                "targetAccount": {"id": A1, "displayName": "Household Checking"},
                "targetSubaccount": {"id": pocket_id, "displayName": pocket, "targetAmount": None,
                                     "belongsToCurrentUser": True, "owner": {"displayName": "Casey Example"},
                                     "primaryOwner": {"id": "u1"}}}

    def op_PocketPlanScreen(self, v):
        return ok({"currentUser": {"id": "u1", "spendAccount": {"id": A1, "billReserve": {"id": "br", "allocations": [
            self._alloc(ALLOC_GROC, GROC, "Groceries", 10000, per=2300),
            self._alloc(ALLOC_VAC, VAC, "Vacation", 80000, freq="MONTHLY", per=80000),
        ]}}}})

    def op_ExistingPocketAllocation(self, v):
        by = {ALLOC_GROC: self._alloc(ALLOC_GROC, GROC, "Groceries", 10000, per=2300),
              ALLOC_VAC: self._alloc(ALLOC_VAC, VAC, "Vacation", 80000, freq="MONTHLY", per=80000)}
        a = by.get(v["allocationId"])
        if not a:
            return ok({"allocation": None})
        # ExistingPocketAllocation shape (no perOccurrenceAmount / names on targets)
        slim = {k: a[k] for k in ("id", "nickname", "monthlyTargetAmount", "frequency", "frequencyInterval",
                                  "anchorDate", "endDate", "doNotExceedTarget")}
        slim["targetAccount"] = {"id": a["targetAccount"]["id"]}
        slim["targetSubaccount"] = {"id": a["targetSubaccount"]["id"]}
        return ok({"allocation": slim})

    def op_BudgetIncomeScreen(self, v):
        plan = {"id": FP1, "name": "Paycheck", "type": "PAYCHECK", "amount": 200000, "amountPerYear": 2400000,
                "fundingAmountPerEvent": 100000, "fundingAmountPerYear": 2400000,
                "frequency": "BIMONTHLY", "frequencyInterval": 1, "anchorDate": "2030-01-09",
                "reassignmentRule": {"id": "rr", "match": "payroll", "minAmount": 150000, "maxAmount": 300000,
                                     "transactionType": "ACH"},
                "fundingEvents": [{"id": "fe1", "expectedDate": "2030-01-09", "expectedAmount": 200000,
                                   "neededAmount": 180000, "actualAmount": None, "skipped": False, "isLate": False,
                                   "displayName": "Paycheck", "cashTransaction": None,
                                   "fundingPlan": {"id": FP1, "name": "Paycheck"}}]}
        return ok({"earliestUpcomingFundingDate": "2030-01-09",
                   "currentUser": {"id": "u1", "spendAccount": {"id": A1, "billReserve": {
                       "id": "br",
                       "settings": {"funding": {"subaccount": {"id": AUTO}}},
                       "bills": [{"id": B_ELEC, "amountPerYear": 100000}],
                       "allocations": [{"id": ALLOC_GROC, "monthlyTargetAmount": 10000, "amountPerYear": 360000}],
                       "activeFundingPlans": [plan],
                       "paycheckFundingPlans": [{"id": FP1, "name": "Paycheck", "type": "PAYCHECK", "amount": 200000,
                                                 "frequency": "BIMONTHLY", "frequencyInterval": 1,
                                                 "anchorDate": "2030-01-09", "fundingAmountPerEvent": 100000,
                                                 "amountPerYear": 2400000, "reassignmentRule": plan["reassignmentRule"]}],
                   }}}})

    def op_PaycheckFundingPlanDetails(self, v):
        return ok({"fundingPlan": {"id": v["id"], "name": "Paycheck", "type": "PAYCHECK", "amount": 200000,
                                   "frequency": "BIMONTHLY", "frequencyInterval": 1, "anchorDate": "2030-01-09",
                                   "fundingAmountPerEvent": 100000, "account": {"id": A1}, "billReserve": {"id": "br"},
                                   "reassignmentRule": {"id": "rr", "match": "payroll", "minAmount": 150000, "maxAmount": 300000,
                                                        "transactionType": "ACH"},
                                   "sourceSubaccount": None, "sourceAccount": {"id": A1},
                                   "permittedActions": {"fundingPlanUpdate": True, "fundingPlanDelete": True}}})

    def op_UpdatePocketAllocation(self, v):
        i = v["input"]
        return ok({"updateAllocation": {"result": {
            "id": i["allocationId"], "nickname": i.get("nickname"),
            "monthlyTargetAmount": i["monthlyTargetAmount"], "frequency": i["frequency"],
            "frequencyInterval": i["frequencyInterval"], "anchorDate": i["anchorDate"],
            "endDate": i.get("endDate"), "doNotExceedTarget": i["doNotExceedTarget"],
            "targetAccount": {"id": A1}, "targetSubaccount": {"id": GROC}}}})

    def op_CreatePocketAllocation(self, v):
        i = v["input"]
        return ok({"createAllocation": {"result": {
            "id": mkid("Allocation", 9), "nickname": i.get("nickname"),
            "monthlyTargetAmount": i["monthlyTargetAmount"], "frequency": i["frequency"],
            "frequencyInterval": i["frequencyInterval"], "anchorDate": i["anchorDate"],
            "endDate": i.get("endDate"), "doNotExceedTarget": i["doNotExceedTarget"],
            "targetAccount": {"id": i["accountId"]}, "targetSubaccount": {"id": i["targetSubaccountId"]}}}})

    def op_DeletePocketAllocation(self, v):
        return ok({"deleteAllocation": {"result": {"id": v["input"]["allocationId"]}}})


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, ".crew-api")
        os.environ["CREW_HOME"] = self.home
        for k in ("CREW_PHONE", "CREW_EMAIL"):
            os.environ.pop(k, None)
        self.fake = Fake()
        C.TRANSPORT = self.fake

    def tearDown(self):
        self.tmp.cleanup()

    def login(self, token="TOK0"):
        store.save_session(token, complete=True, stage="complete")

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def gql_calls(self):
        return [c for c in self.fake.calls if c["url"].endswith("/graphql")]

    def mode(self, p):
        return stat.S_IMODE(os.stat(p).st_mode)


class TestAuth(Base):
    def test_full_login_flow_and_permissions(self):
        code, out, _ = self.run_cli("auth", "sms-send", "--phone", "+15551234567")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fake.calls[0]["payload"], {"phone": "5551234567"})
        self.assertNotIn("5551234567", out)
        code, out, _ = self.run_cli("auth", "sms-verify", "--code", "123456")
        self.assertEqual(code, 0)
        self.assertEqual(store.load_session()["token"], "SMSTOKEN")
        self.assertFalse(store.load_session()["complete"])
        code, _, err = self.run_cli("autopilot", "status")  # incomplete login refuses
        self.assertEqual(code, 3)
        self.assertIn("incomplete", err)
        code, out, err = self.run_cli("auth", "email-send")  # masked email -> actionable error
        self.assertEqual(code, 2)
        self.assertIn("--email you@example.com", err)
        code, out, _ = self.run_cli("auth", "email-send", "--email", "you@example.com")
        self.assertEqual(code, 0)
        self.assertEqual(store.load_session()["token"], "EMAILSTEP")  # rotation persisted
        code, out, _ = self.run_cli("auth", "email-verify", "--code", "654321")
        self.assertEqual(code, 0)
        s = store.load_session()
        self.assertEqual((s["token"], s["complete"]), ("FINALTOKEN", True))
        self.assertEqual(store.load_pending(), {})
        # permissions
        self.assertEqual(self.mode(self.home), 0o700)
        for f in os.listdir(self.home):
            self.assertEqual(self.mode(os.path.join(self.home, f)), 0o600, f)

    def test_status_never_prints_token_and_is_offline(self):
        self.login("SECRETTOKENVALUE")
        code, out, _ = self.run_cli("auth", "status", "--json")
        self.assertEqual(code, 0)
        self.assertNotIn("SECRETTOKENVALUE", out)
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(json.loads(out)["stage"], "logged_in")

    def test_sms_verify_without_pending(self):
        code, _, err = self.run_cli("auth", "sms-verify", "--code", "123456")
        self.assertEqual(code, 2)
        self.assertIn("crew auth sms-send --phone", err)

    def test_bad_phone(self):
        code, _, err = self.run_cli("auth", "sms-send", "--phone", "12345")
        self.assertEqual(code, 2)
        self.assertIn("+15551234567", err)

    def test_token_import_stdin(self):
        sys.stdin = io.StringIO("authorization: Bearer abc.def-123\n")
        try:
            code, _, _ = self.run_cli("auth", "token-import", "--stdin")
        finally:
            sys.stdin = sys.__stdin__
        self.assertEqual(code, 0)
        self.assertEqual(store.load_session()["token"], "abc.def-123")
        self.assertEqual(self.mode(os.path.join(self.home, "session.json")), 0o600)

    def test_rotation_persisted_after_every_response_even_on_graphql_error(self):
        self.login("TOK0")
        self.fake.rotate = "TOK1"
        self.run_cli("auth", "status", "--check")
        self.assertEqual(store.load_session()["token"], "TOK1")
        self.fake.rotate = "TOK2"
        self.fake.fail_ops.add("CurrentUser")
        self.run_cli("auth", "status", "--check")  # HTTP 200 + graphql errors; fake does not attach a new header
        self.assertEqual(store.load_session()["token"], "TOK1")
        self.fake.fail_ops.clear()
        self.run_cli("pockets", "list")  # AllAccounts then AccountsTile: TOK1 -> TOK2 mid-command
        self.assertEqual(store.load_session()["token"], "TOK2")
        toks = [c["headers"]["Authorization"] for c in self.gql_calls()]
        self.assertEqual(toks[0], "Bearer TOK0")
        # last pockets call used the token saved after the previous response
        self.assertEqual(toks[-1], "Bearer TOK2")
        self.assertIn("Bearer TOK1", toks)

    def test_401_prints_relogin_and_blocks_further_calls(self):
        self.login("TOK0")
        self.fake.status_override = 401
        code, _, err = self.run_cli("pockets", "list")
        self.assertEqual(code, 3)
        self.assertIn("re-login", err)
        self.assertIn("crew login", err)
        self.assertFalse(store.load_session()["usable"])
        n = len(self.fake.calls)
        self.fake.status_override = None
        code, _, err = self.run_cli("pockets", "list")
        self.assertEqual(code, 3)
        self.assertEqual(len(self.fake.calls), n)  # failed fast, no network


class TestLoginCommand(Base):
    def test_noninteractive_login_one_shot(self):
        with unittest.mock.patch.object(cli, "_tty", return_value=False):
            code, out, err = self.run_cli(
                "login", "--phone", "+15551234567", "--sms-code", "123456",
                "--email", "you@example.com", "--email-code", "654321")
        self.assertEqual(code, 0, err or out)
        self.assertIn("Logged in", out)
        session = store.load_session()
        self.assertEqual((session["token"], session["complete"]), ("FINALTOKEN", True))
        self.assertEqual(store.load_pending(), {})
        self.assertNotIn("5551234567", out)
        self.assertNotIn("123456", out)
        self.assertNotIn("654321", out)

    def test_stops_for_sms_code_and_does_not_resend(self):
        with unittest.mock.patch.object(cli, "_tty", return_value=False):
            code, _, err = self.run_cli("login", "--phone", "+15551234567")
        self.assertEqual(code, 2)
        self.assertIn("crew login --sms-code", err)
        self.assertEqual(store.load_pending()["stage"], "sms_sent")
        sends = [c for c in self.fake.calls if c["url"].endswith("/auth/send_sms_otp")]
        self.assertEqual(len(sends), 1)
        with unittest.mock.patch.object(cli, "_tty", return_value=False):
            code, _, err = self.run_cli("login", "--phone", "+15551234567")
        self.assertEqual(code, 2)
        self.assertEqual(len([c for c in self.fake.calls if c["url"].endswith("/auth/send_sms_otp")]), 1)
        with unittest.mock.patch.object(cli, "_tty", return_value=False):
            code, _, err = self.run_cli("login", "--sms-code", "123456")
        self.assertEqual(code, 2)
        self.assertIn("--email you@example.com", err)
        self.assertEqual(store.load_pending()["stage"], "sms_verified")

    def test_single_factor_stops_after_sms(self):
        self.fake.single_factor = True
        with unittest.mock.patch.object(cli, "_tty", return_value=False):
            code, out, err = self.run_cli("login", "--phone", "+15551234567", "--sms-code", "123456")
        self.assertEqual(code, 0, err or out)
        self.assertIn("SMS only", out)
        self.assertTrue(store.load_session()["complete"])
        self.assertFalse(any(c["url"].endswith("/auth/send_email_otp") for c in self.fake.calls))

    def test_already_logged_in_is_noop(self):
        self.login("TOK0")
        with unittest.mock.patch.object(cli, "_tty", return_value=False):
            code, out, _ = self.run_cli("login", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["noop"])
        self.assertEqual(self.fake.calls, [])

    def test_prompts_when_tty(self):
        answers = iter(["+15551234567", "123456", "you@example.com", "654321"])

        def fake_input(_prompt):
            return next(answers)

        def fake_pass(_prompt):
            return next(answers)

        with unittest.mock.patch.object(cli, "_tty", return_value=True), \
                unittest.mock.patch("builtins.input", fake_input), \
                unittest.mock.patch("getpass.getpass", fake_pass):
            code, out, err = self.run_cli("login")
        self.assertEqual(code, 0, err or out)
        self.assertTrue(store.load_session()["complete"])


class TestReads(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_pockets_list_hides_bill_pockets(self):
        code, out, _ = self.run_cli("pockets", "list")
        self.assertEqual(code, 0)
        self.assertIn("Autopilot Funding", out)
        self.assertNotIn("Utilities", out.split("hidden")[0].split("POCKET")[1])
        code, out, _ = self.run_cli("pockets", "list", "--type", "BILL", "--json")
        names = [p["name"] for p in json.loads(out)["pockets"]]
        self.assertEqual(names, ["Utilities"])

    def test_bills_list_order_and_overdue(self):
        code, out, _ = self.run_cli("bills", "list", "--json")
        data = json.loads(out)["bills"]
        self.assertEqual(data[0]["name"], "Water Utility")  # overdue first
        code, out, _ = self.run_cli("bills", "list")
        self.assertIn("OVERDUE since 2030-01-03", out)
        self.assertIn("$123.45", out)
        code, out, _ = self.run_cli("bills", "list", "--overdue", "--json")
        self.assertEqual([b["name"] for b in json.loads(out)["bills"]], ["Water Utility"])

    def test_autopilot_banner(self):
        code, out, _ = self.run_cli("autopilot", "status", "--plans")
        self.assertEqual(code, 0, out)
        self.assertIn("NOT ENOUGH FOR YOUR BILLS", out)
        self.assertIn("Autopilot Funding pocket is negative (-$25.00)", out)
        code, out, _ = self.run_cli("autopilot", "status", "--json")
        d = json.loads(out)
        self.assertTrue(d["banner_not_enough_for_bills"])
        self.assertEqual(d["reserve"]["total_reserved"], 100000)
        self.assertEqual(d["funding"]["pocket"], "Autopilot Funding")
        self.assertEqual(d["funding"]["previous_funding_date"], "2030-01-02")
        self.assertEqual(d["funding"]["next_funding_date"], "2030-01-09")
        self.assertEqual(d["projection"]["asOfDate"], "2030-01-06")
        self.assertEqual(d["shortfall"]["projected_nsf_date"], "2030-01-18")
        row = d["projection"]["rows"][0]
        self.assertEqual(row["balance"], d["projection"]["openingBalance"] + row["amount"])

    def test_autopilot_section_error_is_isolated(self):
        self.fake.fail_ops.add("AutopilotReserveProjectionScreen")
        code, out, _ = self.run_cli("autopilot", "status", "--json")
        self.assertEqual(code, 0)
        d = json.loads(out)
        self.assertIn("projection", d["section_errors"])
        self.assertIsNotNone(d["reserve"]["total_reserved"])

    def test_transactions_paginates_filters_and_sorts(self):
        code, out, _ = self.run_cli("transactions", "list", "--since", "2030-01-01", "--pocket", "Groceries",
                                    "--limit", "3", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 3)
        v = self.fake.last_txn_vars
        self.assertEqual(v["searchFilters"]["subaccountId"], GROC)
        self.assertTrue(v["searchFilters"]["occurredAt"]["gte"].startswith("2030-01-01T"))
        self.assertEqual(v["sort"], {"field": "OCCURRED_AT", "direction": "DESC"})
        self.assertEqual(v["accountId"], A1)

    def test_destinations_tolerates_failed_sections(self):
        self.fake.fail_ops.add("TransferScreen")
        code, out, _ = self.run_cli("transfers", "destinations", "--name", "riley", "--json")
        self.assertEqual(code, 0)
        d = json.loads(out)
        self.assertIn("family", d["section_errors"])
        self.assertIn("Riley Savings", [e["name"] for e in d["destinations"]])


class TestWrites(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_dry_runs_make_no_http_calls_with_ids(self):
        for argv in (["bills", "pay-extra", "--bill", B_ELEC, "--transaction", TXN1],
                     ["bills", "unassign", "--transaction", TXN1],
                     ["transfers", "create", "--from", CHK, "--to", GROC, "--amount", "200"]):
            self.fake.calls.clear()
            code, out, _ = self.run_cli(*argv)
            self.assertEqual(code, 0, out)
            self.assertIn("DRY RUN", out)
            self.assertIn("mutation ", out)
            self.assertEqual(self.fake.calls, [])
        code, out, _ = self.run_cli("transfers", "create", "--from", CHK, "--to", GROC, "--amount", "1,400.50", "--json")
        d = json.loads(out)
        self.assertEqual(d["variables"]["input"]["amount"], 140050)
        self.assertTrue(d["dry_run"] and not d["executed"])

    def test_update_dry_run_with_id_and_rule_warns_but_works_offline(self):
        self.fake.status_override = 401  # any network use would explode
        store.save_session("T", complete=True, usable=False)
        code, out, _ = self.run_cli("bills", "update", "--bill", B_NET, "--max-amount", "90.00")
        self.assertEqual(code, 0, out)
        self.assertIn("9000", out)
        self.assertIn("warning", out)

    def test_pay_extra_yes_by_name_and_noop(self):
        code, out, _ = self.run_cli("bills", "pay-extra", "--bill", "electric", "--transaction", TXN1, "--yes")
        self.assertEqual(code, 0, out)
        sent = [c for c in self.gql_calls() if c["payload"].get("operationName") == "CreateUnscheduledBillPayment"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["payload"]["variables"]["input"], {"billId": B_ELEC, "cashTransactionId": TXN1})
        # already assigned to same bill -> no-op, no mutation
        self.fake.calls.clear()
        self.fake.txn_bill = {"id": B_ELEC, "name": "Electric Co"}
        code, out, _ = self.run_cli("bills", "pay-extra", "--bill", B_ELEC, "--transaction", TXN1, "--yes")
        self.assertEqual(code, 0)
        self.assertIn("no-op", out)
        self.assertFalse([c for c in self.gql_calls() if c["payload"].get("operationName") == "CreateUnscheduledBillPayment"])
        # assigned elsewhere -> refused
        self.fake.txn_bill = {"id": B_WATER, "name": "Water Utility"}
        code, _, err = self.run_cli("bills", "pay-extra", "--bill", B_ELEC, "--transaction", TXN1, "--yes")
        self.assertEqual(code, 4)
        self.assertIn("unassign", err)

    def test_unassign_noop_when_unassigned(self):
        code, out, _ = self.run_cli("bills", "unassign", "--transaction", TXN1, "--yes")
        self.assertEqual(code, 0)
        self.assertIn("no-op", out)
        self.fake.txn_bill = {"id": B_ELEC, "name": "Electric Co"}
        code, out, _ = self.run_cli("bills", "unassign", "--transaction", TXN1, "--yes")
        self.assertIn("detached", out)

    def test_bill_update_merges_rule(self):
        code, out, _ = self.run_cli("bills", "update", "--bill", "Internet Co", "--max-amount", "90.00", "--json")
        self.assertEqual(code, 0, out)
        d = json.loads(out)
        self.assertEqual(d["variables"]["input"]["reassignmentRule"],
                         {"match": "internet co", "minAmount": 2000, "maxAmount": 9000, "transactionType": "CARD"})
        self.assertEqual(d["variables"]["input"]["billId"], B_NET)

    def test_bill_update_inverted_range_and_no_changes(self):
        code, _, err = self.run_cli("bills", "update", "--bill", "Internet Co", "--max-amount", "5")
        self.assertEqual(code, 2)
        self.assertIn("inverted", err)
        code, _, err = self.run_cli("bills", "update", "--bill", "Internet Co")
        self.assertEqual(code, 2)
        self.assertIn("--amount 123.45", err)

    def test_name_ambiguity_and_not_found(self):
        code, _, err = self.run_cli("bills", "pay-extra", "--bill", "internet co", "--transaction", TXN1)
        self.assertEqual(code, 0)  # exact name "Internet Co" wins over substring
        code, _, err = self.run_cli("transfers", "create", "--from", "Checking", "--to", "gift", "--amount", "5")
        self.assertEqual(code, 2)
        self.assertIn("ambiguous", err)
        self.assertIn("id:", err)
        code, _, err = self.run_cli("transfers", "create", "--from", "Checking", "--to", "Grocry", "--amount", "5")
        self.assertEqual(code, 2)
        self.assertIn("Closest", err)

    def test_transfer_yes_and_duplicate_guard(self):
        argv = ["transfers", "create", "--from", "Checking", "--to", "Groceries", "--amount", "200", "--yes"]
        code, out, _ = self.run_cli(*argv)
        self.assertEqual(code, 0, out)
        sent = [c for c in self.gql_calls() if c["payload"].get("operationName") == "InitiateTransferRuth"]
        self.assertEqual(sent[0]["payload"]["variables"]["input"],
                         {"accountFromId": CHK, "accountToId": GROC, "amount": 20000})
        code, _, err = self.run_cli(*argv)
        self.assertEqual(code, 4)
        self.assertIn("idempotency", err)
        self.assertEqual(len([c for c in self.gql_calls() if c["payload"].get("operationName") == "InitiateTransferRuth"]), 1)
        # dry-run of the same shows the guard
        code, out, _ = self.run_cli("transfers", "create", "--from", "Checking", "--to", "Groceries", "--amount", "200")
        self.assertIn("WOULD REFUSE", out)
        # different amount is fine; --force overrides
        code, _, _ = self.run_cli("transfers", "create", "--from", "Checking", "--to", "Groceries", "--amount", "201", "--yes")
        self.assertEqual(code, 0)
        code, _, _ = self.run_cli(*argv, "--force")
        self.assertEqual(code, 0)

    def test_duplicate_expires_after_10_minutes(self):
        import time
        store.record_transfer({"ts": time.time() - 700, "from_id": CHK, "to_id": GROC, "cents": 20000, "status": "ok"})
        code, _, _ = self.run_cli("transfers", "create", "--from", "Checking", "--to", "Groceries", "--amount", "200", "--yes")
        self.assertEqual(code, 0)

    def test_network_error_leaves_attempted_and_blocks_retry(self):
        def boom(*a, **k):
            raise TimeoutError("timed out")
        orig = self.fake.post
        self.fake.post = lambda url, h, b, t=30: boom() if json.loads(b).get("operationName") == "InitiateTransferRuth" else orig(url, h, b, t)
        argv = ["transfers", "create", "--from", CHK, "--to", GROC, "--amount", "10", "--yes"]
        code, _, err = self.run_cli(*argv)
        self.assertEqual(code, 1)
        self.assertIn("do NOT blindly retry", err)
        self.fake.post = orig
        code, _, err = self.run_cli(*argv)
        self.assertEqual(code, 4)
        self.assertIn("outcome unknown", err)

    def test_pockets_set_math(self):
        # Groceries $80.00 -> $200.00 : move $120.00 from Checking into Groceries
        code, out, _ = self.run_cli("pockets", "set", "--pocket", "Groceries", "--to", "200", "--from", "Checking", "--json")
        self.assertEqual(code, 0, out)
        i = json.loads(out)["variables"]["input"]
        self.assertEqual(i, {"accountFromId": CHK, "accountToId": GROC, "amount": 12000})
        # Groceries $80.00 -> $50.00 : move $30.00 back out
        code, out, _ = self.run_cli("pockets", "set", "--pocket", "Groceries", "--to", "50", "--from", "Checking", "--json")
        i = json.loads(out)["variables"]["input"]
        self.assertEqual(i, {"accountFromId": GROC, "accountToId": CHK, "amount": 3000})
        # already there
        code, out, _ = self.run_cli("pockets", "set", "--pocket", "Groceries", "--to", "80", "--from", "Checking")
        self.assertIn("no-op", out)
        # warns when source is short
        code, out, _ = self.run_cli("pockets", "set", "--pocket", "Vacation", "--to", "1400", "--from", "Checking")
        self.assertIn("warning", out)
        # dry-run never mutated
        self.assertFalse([c for c in self.gql_calls() if c["payload"].get("operationName") == "InitiateTransferRuth"])

    def test_bill_delete_is_exact_name_and_dry_run(self):
        code, out, _ = self.run_cli("bills", "delete", "--bill", "Electric Co")
        self.assertEqual(code, 0, out)
        self.assertIn("DRY RUN", out)
        self.assertIn("deleteBill", out)
        self.assertFalse(any(c["payload"].get("operationName") == "ArchiveBill" for c in self.gql_calls()))
        code, _, err = self.run_cli("bills", "delete", "--bill", "electric")
        self.assertEqual(code, 2)
        self.assertIn("exact-name", err)
        code, out, _ = self.run_cli("bills", "delete", "--bill", "Electric Co", "--yes")
        self.assertEqual(code, 0, out)
        sent = [c for c in self.gql_calls() if c["payload"].get("operationName") == "ArchiveBill"]
        self.assertEqual(sent[-1]["payload"]["variables"]["input"], {"billId": B_ELEC})

    def test_bill_create_dry_run_then_yes(self):
        args = ("bills", "create", "--name", "Annual Club", "--amount", "120.50", "--anchor-date", "2031-11-27",
                "--frequency", "monthly", "--interval", "12", "--match", "Annual Club",
                "--min-amount", "110", "--max-amount", "130")
        code, out, _ = self.run_cli(*args, "--json")
        self.assertEqual(code, 0, out)
        d = json.loads(out)
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["operation"], "CreateBill")
        self.assertEqual(d["variables"]["input"], {
            "accountId": A1, "name": "Annual Club", "amount": 12050, "anchorDate": "2031-11-27",
            "frequency": "MONTHLY", "frequencyInterval": 12,
            "reassignmentRule": {"match": "Annual Club", "minAmount": 11000, "maxAmount": 13000}})
        self.assertFalse(any(c["payload"].get("operationName") == "CreateBill" for c in self.gql_calls()))
        code, out, _ = self.run_cli(*args, "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("created bill Annual Club", out)
        sent = [c for c in self.gql_calls() if c["payload"].get("operationName") == "CreateBill"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["payload"]["variables"]["input"]["frequencyInterval"], 12)

    def test_bill_create_defaults_and_guards(self):
        code, out, _ = self.run_cli("bills", "create", "--name", "Streaming Plus Two", "--amount", "9.99",
                                    "--anchor-date", "2031-01-15", "--json")
        self.assertEqual(code, 0, out)
        inp = json.loads(out)["variables"]["input"]
        self.assertEqual((inp["frequency"], inp["frequencyInterval"], inp["reassignmentRule"]), ("MONTHLY", 1, {}))
        # duplicate exact name is refused, even with a case change or a curly apostrophe
        code, _, err = self.run_cli("bills", "create", "--name", "electric co", "--amount", "5", "--anchor-date", "2031-01-15")
        self.assertEqual(code, 4)
        self.assertIn("already exists", err)
        code, _, err = self.run_cli("bills", "create", "--name", "ELECTRIC CO\u2019", "--amount", "5", "--anchor-date", "2031-01-15")
        self.assertEqual(code, 0)  # trailing curly apostrophe makes it a different name
        code, out, _ = self.run_cli("bills", "create", "--name", "Zed Bill", "--amount", "5", "--anchor-date", "2031-01-15",
                                    "--match", "  ", "--json")
        self.assertEqual(code, 2)
        code, out, _ = self.run_cli("bills", "create", "--name", "Zed Bill", "--amount", "5", "--anchor-date", "2031-01-15",
                                    "--end-date", "2032-01-15", "--auto-adjust", "--yes")
        self.assertEqual(code, 0, out)
        sent = [c for c in self.gql_calls() if c["payload"].get("operationName") == "CreateBill"][-1]
        self.assertEqual(sent["payload"]["variables"]["input"]["endDate"], "2032-01-15")
        self.assertIs(sent["payload"]["variables"]["input"]["autoAdjustAmount"], True)
        code, out, _ = self.run_cli("bills", "create", "--name", "Electric Co", "--amount", "5",
                                    "--anchor-date", "2031-01-15", "--allow-duplicate")
        self.assertEqual(code, 0, out)
        # bad input sends no mutation
        creates = lambda: sum(c["payload"].get("operationName") == "CreateBill" for c in self.gql_calls())
        before = creates()
        for bad in (("--amount", "0"), ("--amount", "1.234"), ("--amount", "21474836.48"),
                    ("--end-date", "2030-01-01"), ("--anchor-date", "2031-13-40"),
                    ("--interval", "0"), ("--min-amount", "50", "--max-amount", "10")):
            argv = ["bills", "create", "--name", "Zed Bill", "--amount", "5", "--anchor-date", "2031-01-15"]
            for k, v in zip(bad[::2], bad[1::2]):
                if k in argv:
                    argv[argv.index(k) + 1] = v
                else:
                    argv += [k, v]
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 2, (bad, err))
        self.assertEqual(creates(), before)

    def test_bill_create_empty_result_is_an_error(self):
        self.fake.op_CreateBill = lambda v: ok({"createBill": None})
        code, _, err = self.run_cli("bills", "create", "--name", "Zed Bill", "--amount", "5",
                                    "--anchor-date", "2031-01-15", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("returned no bill", err)

    def test_bill_create_account_override_skips_lookup(self):
        code, out, _ = self.run_cli("bills", "create", "--name", "Zed Bill", "--amount", "5",
                                    "--anchor-date", "2031-01-15", "--account", A2, "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["variables"]["input"]["accountId"], A2)

    def test_yes_and_dry_run_conflict(self):
        code, _, err = self.run_cli("transfers", "create", "--from", "a", "--to", "b", "--amount", "1", "--yes", "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("not allowed with", err)


class TestCards(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def sent(self, op):
        return [c["payload"] for c in self.gql_calls() if c["payload"].get("operationName") == op]

    def test_list_hides_deactivated_and_dedupes(self):
        code, out, _ = self.run_cli("cards", "list", "--json")
        self.assertEqual(code, 0, out)
        d = json.loads(out)
        self.assertEqual(d["hidden_inactive"], 1)
        self.assertEqual(sorted(c["last_four"] for c in d["cards"]), ["1111", "2222", "3333", "4444"])
        bills = next(c for c in d["cards"] if c["last_four"] == "1111")
        self.assertEqual((bills["type"], bills["form_factor"], bills["pocket"]), ("credit", "virtual", "Groceries"))
        self.assertEqual([b["name"] for b in bills["bills"]], ["Electric Co"])
        self.assertEqual(bills["owner"], "Casey")
        phys = next(c for c in d["cards"] if c["last_four"] == "4444")
        self.assertEqual((phys["form_factor"], phys["pocket"]), ("physical", None))
        code, out, _ = self.run_cli("cards", "list", "--all", "--json")
        self.assertEqual(json.loads(out)["count"], 5)

    def test_list_text_table(self):
        code, out, _ = self.run_cli("cards", "list")
        self.assertEqual(code, 0, out)
        self.assertIn("Core Bills", out)
        self.assertIn("1111", out)
        self.assertIn("credit", out)
        self.assertIn("Electric Co", out)
        self.assertIn("1 deactivated hidden", out)

    def test_cancel_dry_run_then_yes(self):
        code, out, _ = self.run_cli("cards", "cancel", "Old Gym", "--json")
        self.assertEqual(code, 0, out)
        d = json.loads(out)
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["variables"], {"input": {"debitCardId": C_OLD}})
        self.assertEqual(self.sent("CancelDebitCard"), [])
        code, out, _ = self.run_cli("cards", "cancel", "3333", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("cancelled card Old Gym", out)
        sent = self.sent("CancelDebitCard")
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["variables"], {"input": {"debitCardId": C_OLD}})

    def test_cancel_refuses_attached_bill_unless_force(self):
        code, _, err = self.run_cli("cards", "cancel", "1111", "--yes")
        self.assertEqual(code, 4)
        self.assertIn("Electric Co", err)
        self.assertEqual(self.sent("CancelDebitCard"), [])
        code, out, _ = self.run_cli("cards", "cancel", "1111", "--force", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Electric Co", json.loads(out)["warning"])
        self.assertEqual(self.sent("CancelDebitCard"), [])
        code, out, _ = self.run_cli("cards", "cancel", "1111", "--force", "--yes")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.sent("CancelDebitCard")), 1)

    def test_cancel_already_deactivated_is_noop(self):
        self.fake.cards_override = [self.fake._card(C_DEAD, "Old Gym", "3333", status="DEACTIVATED")]
        code, out, _ = self.run_cli("cards", "cancel", "3333", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("no-op", out)
        self.assertEqual(self.sent("CancelDebitCard"), [])

    def test_deactivated_card_never_resolves_to_a_different_active_card(self):
        self.fake.cards_override = [self.fake._card(C_DEAD, "Gym", "3333", status="DEACTIVATED"),
                                    self.fake._card(C_OLD, "Gym Replacement", "4321")]
        code, out, err = self.run_cli("cards", "cancel", "Gym", "--yes")
        self.assertEqual(code, 0, err)
        self.assertIn("no-op", out)  # the exact name is the deactivated card
        self.assertEqual(self.sent("CancelDebitCard"), [])
        self.fake.cards_override = [self.fake._card(C_DEAD, "Gym", "3333", status="DEACTIVATED"),
                                    self.fake._card(C_OLD, "Gym", "3333")]
        for ref in ("Gym", "3333"):
            code, _, err = self.run_cli("cards", "cancel", ref, "--yes")
            self.assertEqual(code, 2, ref)
            self.assertIn("ambiguous", err)
        self.assertEqual(self.sent("CancelDebitCard"), [])
        code, out, _ = self.run_cli("cards", "cancel", "id:" + C_OLD, "--json")
        self.assertEqual(json.loads(out)["variables"]["input"]["debitCardId"], C_OLD)

    def test_abbreviated_flags_are_rejected_before_any_call(self):
        for argv in (("cards", "cancel", "1111", "--y", "--f"), ("cards", "cancel", "3333", "--y"),
                     ("cards", "update", "3333", "--pocket", "Groceries", "--y"),
                     ("bills", "attach-card", "Internet Co", "1111", "--y"),
                     ("bills", "create", "--name", "X", "--amount", "1", "--anchor-date", "2031-01-01", "--y"),
                     ("--js", "cards", "list"), ("login", "--sms", "123456")):
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
        self.assertEqual(self.gql_calls(), [])

    def test_card_selectors(self):
        for ref in ("2222", "*2222", "Spending", "spend", "id:" + C_SPEND, C_SPEND):
            code, out, err = self.run_cli("cards", "cancel", ref, "--json")
            self.assertEqual(code, 0, (ref, out, err))
            self.assertEqual(json.loads(out)["variables"]["input"]["debitCardId"], C_SPEND, ref)
        code, _, err = self.run_cli("cards", "cancel", "9999")
        self.assertEqual(code, 2)
        self.assertIn("No card ends in 9999", err)
        code, _, err = self.run_cli("cards", "cancel", "Nope Card")
        self.assertEqual(code, 2)
        self.assertIn("No card matches", err)
        self.fake.cards_override = [self.fake._card(C_SPEND, "Spending", "2222"),
                                    self.fake._card(C_DUP, "Spending Two", "2222")]
        code, _, err = self.run_cli("cards", "cancel", "2222")
        self.assertEqual(code, 2)
        self.assertIn("ambiguous", err)
        code, out, err = self.run_cli("cards", "cancel", "Spending", "--json")
        self.assertEqual(code, 0, err)  # the exact name wins over the substring match
        self.assertEqual(json.loads(out)["variables"]["input"]["debitCardId"], C_SPEND)
        self.fake.cards_override = [self.fake._card(C_NEW, "2024", "7777")]
        code, out, err = self.run_cli("cards", "cancel", "2024", "--json")  # a name that looks like last 4
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["variables"]["input"]["debitCardId"], C_NEW)

    def test_update_moves_pocket_with_only_two_fields(self):
        code, out, _ = self.run_cli("cards", "update", "3333", "--pocket", "Groceries", "--json")
        self.assertEqual(code, 0, out)
        d = json.loads(out)
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["variables"], {"input": {"debitCardId": C_OLD, "subaccountId": GROC}})
        self.assertEqual(d["from_pocket"], "Vacation")
        self.assertEqual(self.sent("UpdateVirtualDebitCard"), [])
        code, out, _ = self.run_cli("cards", "update", "Old Gym", "--pocket", "id:" + GROC, "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("moved card Old Gym", out)
        sent = self.sent("UpdateVirtualDebitCard")
        self.assertEqual(sent[0]["variables"], {"input": {"debitCardId": C_OLD, "subaccountId": GROC}})

    def test_update_for_a_card_on_another_account_still_only_uses_spend_account_pockets(self):
        other = self.fake._card(C_OLD, "Old Gym", "3333", pocket=(VAC, "Vacation"))
        other["account"]["id"] = A3
        self.fake.cards_override = [other]
        code, out, _ = self.run_cli("cards", "update", "3333", "--pocket", "Groceries", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["variables"]["input"]["subaccountId"], GROC)
        code, _, _ = self.run_cli("cards", "update", "3333", "--pocket", "Riley Savings", "--yes")
        self.assertEqual(code, 2)

    def test_update_refuses_a_pocket_outside_the_spend_account(self):
        for ref in ("Riley Savings", "id:" + RILEY_SAVE):
            code, _, err = self.run_cli("cards", "update", "3333", "--pocket", ref, "--yes")
            self.assertEqual(code, 2, ref)
        self.assertEqual(self.sent("UpdateVirtualDebitCard"), [])

    def test_mutations_must_confirm_the_requested_change(self):
        def fails(*argv):
            code, _, err = self.run_cli(*argv, "--yes")
            self.assertEqual(code, 1, argv)
            self.assertIn("did not confirm", err)
        self.fake.op_UpdateVirtualDebitCard = lambda v: ok({"updateVirtualDebitCard": {"result": {
            "id": v["input"]["debitCardId"], "subaccount": {"id": CHK, "name": "Checking"}}}})
        fails("cards", "update", "3333", "--pocket", "Groceries")
        self.fake.op_UpdateVirtualDebitCard = lambda v: ok({"updateVirtualDebitCard": {"result": {
            "id": C_SPEND, "subaccount": {"id": v["input"]["subaccountId"], "name": "Groceries"}}}})
        fails("cards", "update", "3333", "--pocket", "Groceries")
        self.fake.op_CancelDebitCard = lambda v: ok({"cancelDebitCard": {"result": {
            "id": v["input"]["debitCardId"], "status": "ACTIVATED"}}})
        fails("cards", "cancel", "3333")
        self.fake.op_CancelDebitCard = lambda v: ok({"cancelDebitCard": {"result": {
            "id": C_SPEND, "status": "DEACTIVATING"}}})
        fails("cards", "cancel", "3333")
        self.fake.op_AttachVirtualDebitCardToBill = lambda v: ok({"attachVirtualDebitCardToBill": {"result": {
            "id": B_ELEC, "reassignmentRule": {"debitCard": {"id": v["input"]["debitCardId"]}}}}})
        fails("bills", "attach-card", "Internet Co", "1111")
        self.fake.op_AttachVirtualDebitCardToBill = lambda v: ok({"attachVirtualDebitCardToBill": {"result": {
            "id": v["input"]["billId"], "reassignmentRule": {"debitCard": {"id": C_SPEND}}}}})
        fails("bills", "attach-card", "Internet Co", "1111")

    def test_attach_card_by_bill_id_missing_from_the_overview(self):
        other = mkid("Bill", 77)
        code, out, _ = self.run_cli("bills", "attach-card", "id:" + other, "1111", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["variables"]["input"]["billId"], other)
        self.assertTrue(any(c["payload"].get("operationName") == "BillDetailsScreen" for c in self.gql_calls()))

    def test_update_noop_physical_and_unknown_pocket(self):
        code, out, _ = self.run_cli("cards", "update", "3333", "--pocket", "Vacation", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("no-op", out)
        code, _, err = self.run_cli("cards", "update", "4444", "--pocket", "Groceries", "--yes")
        self.assertEqual(code, 2)
        self.assertIn("physical", err)
        code, _, err = self.run_cli("cards", "update", "3333", "--pocket", "Nowhere", "--yes")
        self.assertEqual(code, 2)
        self.assertEqual(self.sent("UpdateVirtualDebitCard"), [])
        code, _, err = self.run_cli("cards", "update", "3333")
        self.assertEqual(code, 2)

    def test_attach_card_dry_run_then_yes(self):
        code, out, _ = self.run_cli("bills", "attach-card", "Internet Co", "1111", "--json")
        self.assertEqual(code, 0, out)
        d = json.loads(out)
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["variables"], {"input": {"billId": B_NET, "debitCardId": C_BILLS}})
        self.assertEqual(d["current_card_label"], "none")
        self.assertEqual(self.sent("AttachVirtualDebitCardToBill"), [])
        code, out, _ = self.run_cli("bills", "attach-card", "Internet Co", "Core Bills", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("attached card Core Bills", out)
        sent = self.sent("AttachVirtualDebitCardToBill")
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["variables"], {"input": {"billId": B_NET, "debitCardId": C_BILLS}})

    def test_attach_card_noop_and_guards(self):
        orig = self.fake._bills

        def bills():
            rows = orig()
            rows[1]["reassignmentRule"]["debitCard"] = {"id": C_BILLS, "status": "ACTIVATED", "frozenStatus": "UNFROZEN"}
            return rows
        self.fake._bills = bills
        code, out, _ = self.run_cli("bills", "attach-card", "Internet Co", "1111", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("no-op", out)
        code, out, _ = self.run_cli("bills", "attach-card", "Internet Co", "2222", "--json")
        self.assertEqual(json.loads(out)["current_card_label"], "Core Bills \u2022\u20221111")
        self.assertEqual(self.sent("AttachVirtualDebitCardToBill"), [])
        code, _, err = self.run_cli("bills", "attach-card", "Nope Bill", "1111", "--yes")
        self.assertEqual(code, 2)
        self.fake.cards_override = [self.fake._card(C_DEAD, "Old Gym", "3333", status="DEACTIVATED"),
                                    self.fake._card(C_NEW, "Waiting", "6666", status="PENDING_ACTIVATION"),
                                    self.fake._card(C_PHYS, "Wallet", "4444", ff="PHYSICAL")]
        for ref, word in (("3333", "DEACTIVATED"), ("6666", "PENDING_ACTIVATION"), ("4444", "physical")):
            code, _, err = self.run_cli("bills", "attach-card", "Internet Co", ref, "--yes")
            self.assertEqual(code, 4, ref)
            self.assertIn(word, err)
        self.assertEqual(self.sent("AttachVirtualDebitCardToBill"), [])
        code, _, err = self.run_cli("bills", "attach-card", "Internet Co")
        self.assertEqual(code, 2)

    def test_attach_card_unconfirmed_result_is_an_error(self):
        self.fake.op_AttachVirtualDebitCardToBill = lambda v: ok({"attachVirtualDebitCardToBill": None})
        code, _, err = self.run_cli("bills", "attach-card", "Internet Co", "1111", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("did not confirm", err)

    def test_yes_and_dry_run_conflict(self):
        code, _, err = self.run_cli("cards", "cancel", "3333", "--yes", "--dry-run")
        self.assertEqual(code, 2)


class TestMoney(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(ops.parse_money("$1,400"), 140000)
        self.assertEqual(ops.parse_money("0.07"), 7)
        self.assertEqual(ops.parse_money("0", allow_zero=True), 0)
        for bad in ("0", "-5", "abc", "1.234", ""):
            with self.assertRaises(C.CrewError):
                ops.parse_money(bad)
        self.assertEqual(ops.fmt(-12345), "-$123.45")

    def test_ids(self):
        self.assertTrue(ops.looks_like_id(CHK))
        self.assertTrue(ops.looks_like_id("id:whatever"))
        self.assertFalse(ops.looks_like_id("Autopilot Funding"))
        self.assertFalse(ops.looks_like_id("Checking"))


class TestSubprocess(unittest.TestCase):
    """Real launcher: help trees, usage errors, no network needed."""

    def run_crew(self, *args):
        env = dict(os.environ, CREW_HOME=tempfile.mkdtemp())
        return subprocess.run([os.path.join(ROOT, "bin", "crew"), *args], capture_output=True, text=True, env=env)

    def test_every_leaf_has_help_with_examples(self):
        leaves = [("auth", v) for v in ("sms-send", "sms-verify", "email-send", "email-verify", "status", "logout", "token-import")]
        leaves += [("pockets", "list"), ("pockets", "set"), ("bills", "list"), ("bills", "pay-extra"),
                   ("bills", "pay-occurrence"), ("bills", "unassign"), ("bills", "create"), ("bills", "attach-card"), ("bills", "update"), ("bills", "delete"),
                   ("cards", "list"), ("cards", "cancel"), ("cards", "update"),
                   ("plan", "list"), ("plan", "set"), ("plan", "create"), ("plan", "delete"),
                   ("income", "list"), ("autopilot", "status"),
                   ("transactions", "list"), ("transfers", "destinations"), ("transfers", "create")]
        for res, verb in leaves:
            r = self.run_crew(res, verb, "--help")
            self.assertEqual(r.returncode, 0, (res, verb, r.stderr))
            self.assertIn("Examples:", r.stdout, (res, verb))
            self.assertIn(f"crew {res} {verb}", r.stdout, (res, verb))
        for res in ("auth", "pockets", "bills", "cards", "plan", "income", "autopilot", "transactions", "transfers"):
            r = self.run_crew(res, "--help")
            self.assertEqual(r.returncode, 0)
            self.assertIn("Examples:", r.stdout)
        r = self.run_crew("login", "--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Examples:", r.stdout)
        self.assertIn("--sms-code", r.stdout)
        self.assertIn("--email-code", r.stdout)
        self.assertIn("crew login --phone +15551234567", r.stdout)
        bills = self.run_crew("bills", "list", "--help")
        self.assertIn("--name electric", bills.stdout)

    def test_usage_errors_carry_example(self):
        r = self.run_crew("pockets", "set", "--pocket", "Groceries")
        self.assertEqual(r.returncode, 2)
        self.assertIn("Example: crew pockets set --pocket Groceries --to 200 --from Checking", r.stderr)
        r = self.run_crew("bogus")
        self.assertEqual(r.returncode, 2)
        r = self.run_crew("pockets", "list")
        self.assertEqual(r.returncode, 3)
        self.assertIn("crew login", r.stderr)


class TestPlanAndIncome(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_plan_list_shows_monthly_and_per_contribution(self):
        code, out, _ = self.run_cli("plan", "list", "--json")
        self.assertEqual(code, 0, out)
        rows = json.loads(out)["allocations"]
        groceries = next(a for a in rows if a["pocket"] == "Groceries")
        self.assertEqual(groceries["monthly"], 10000)
        self.assertEqual(groceries["frequency"], "WEEKLY")
        self.assertEqual(groceries["per_contribution"], 2300)
        self.assertFalse(groceries["per_contribution_derived"])
        self.assertIn("Groceries", self.run_cli("plan", "list")[1])
        self.assertIn("$23.00", self.run_cli("plan", "list")[1])

    def test_plan_set_merges_and_dry_runs_offline_with_id(self):
        code, out, _ = self.run_cli("plan", "set", "--pocket", "Groceries", "--monthly", "123", "--json")
        self.assertEqual(code, 0, out)
        d = json.loads(out)
        self.assertTrue(d["dry_run"])
        inp = d["variables"]["input"]
        self.assertEqual(inp["allocationId"], ALLOC_GROC)
        self.assertEqual(inp["monthlyTargetAmount"], 12300)
        self.assertEqual(inp["frequency"], "WEEKLY")
        self.assertEqual(inp["frequencyInterval"], 1)
        self.assertEqual(inp["anchorDate"], "2030-01-02")
        self.assertTrue(inp["doNotExceedTarget"])
        self.assertEqual(self.gql_calls()[-1]["payload"]["operationName"], "ExistingPocketAllocation")
        self.assertFalse(any(c["payload"].get("operationName") == "UpdatePocketAllocation" for c in self.gql_calls()))
        # $123.00/month weekly derives to 2829 cents
        self.assertEqual(d["per_contribution"], 2829)
        self.assertTrue(d["per_contribution_derived"])

    def test_plan_set_yes_and_noop_create_when_exists(self):
        code, out, _ = self.run_cli("plan", "set", "--pocket", "Groceries", "--monthly", "123", "--yes")
        self.assertEqual(code, 0, out)
        sent = [c for c in self.gql_calls() if c["payload"].get("operationName") == "UpdatePocketAllocation"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["payload"]["variables"]["input"]["monthlyTargetAmount"], 12300)
        code, _, err = self.run_cli("plan", "create", "--pocket", "Groceries", "--monthly", "123",
                                    "--frequency", "weekly", "--anchor-date", "2030-01-16")
        self.assertEqual(code, 4)
        self.assertIn("already", err)

    def test_plan_create_and_delete(self):
        # Checking has no allocation
        code, out, _ = self.run_cli("plan", "create", "--pocket", "Checking", "--monthly", "50",
                                    "--frequency", "weekly", "--anchor-date", "2030-01-16", "--json")
        self.assertEqual(code, 0, out)
        d = json.loads(out)
        self.assertEqual(d["variables"]["input"]["targetSubaccountId"], CHK)
        self.assertEqual(d["variables"]["input"]["accountId"], A1)
        self.assertEqual(d["variables"]["input"]["frequency"], "WEEKLY")
        self.assertTrue(d["variables"]["input"]["doNotExceedTarget"])
        self.assertTrue(d["dry_run"])
        code, out, _ = self.run_cli("plan", "create", "--pocket", "Checking", "--monthly", "50",
                                    "--frequency", "weekly", "--anchor-date", "2030-01-16", "--yes")
        self.assertEqual(code, 0, out)
        self.assertTrue(any(c["payload"].get("operationName") == "CreatePocketAllocation" for c in self.gql_calls()))
        # delete requires confirm-name on --yes
        code, out, _ = self.run_cli("plan", "delete", "--pocket", "Groceries")
        self.assertEqual(code, 0, out)
        self.assertIn("DRY RUN", out)
        self.assertIn("confirm-name", out)
        code, _, err = self.run_cli("plan", "delete", "--pocket", "Groceries", "--yes")
        self.assertEqual(code, 2)
        self.assertIn("confirm-name", err)
        code, _, err = self.run_cli("plan", "delete", "--pocket", "Groceries", "--confirm-name", "Nope", "--yes")
        self.assertEqual(code, 2)
        self.assertIn("does not match", err)
        code, out, _ = self.run_cli("plan", "delete", "--pocket", "Groceries", "--confirm-name", "Groceries", "--yes")
        self.assertEqual(code, 0, out)
        self.assertTrue(any(c["payload"].get("operationName") == "DeletePocketAllocation" for c in self.gql_calls()))

    def test_income_list(self):
        code, out, _ = self.run_cli("income", "list", "--json")
        self.assertEqual(code, 0, out)
        d = json.loads(out)
        self.assertEqual(d["earliest_upcoming_funding_date"], "2030-01-09")
        self.assertEqual(d["plans"][0]["name"], "Paycheck")
        self.assertEqual(d["plans"][0]["fundingAmountPerEvent"], 100000)
        self.assertEqual(d["plans"][0]["sourceAccount"]["id"], A1)
        self.assertIn("Paycheck", self.run_cli("income", "list")[1])

    def test_pay_occurrence(self):
        code, out, _ = self.run_cli("bills", "pay-occurrence", "--bill", B_ELEC, "--transaction", TXN1,
                                    "--date", "2030-01-15")
        self.assertEqual(code, 0, out)
        self.assertIn("DRY RUN", out)
        self.assertIn("AssignTransactionToBillPaymentByDate", out)
        self.assertEqual(self.fake.calls, [])  # id-form dry-run is offline
        code, out, _ = self.run_cli("bills", "pay-occurrence", "--bill", "Electric", "--transaction", TXN1,
                                    "--date", "2030-01-15", "--yes")
        self.assertEqual(code, 0, out)
        sent = [c for c in self.gql_calls() if c["payload"].get("operationName") == "AssignTransactionToBillPaymentByDate"]
        self.assertEqual(sent[0]["payload"]["variables"]["input"],
                         {"billId": B_ELEC, "cashTransactionId": TXN1, "expectedDate": "2030-01-15"})
        self.assertIn("date", sent[0]["payload"]["variables"])
        code, _, err = self.run_cli("bills", "pay-occurrence", "--bill", B_ELEC, "--transaction", TXN1,
                                    "--date", "15/01/2030")
        self.assertEqual(code, 2)
        self.assertIn("YYYY-MM-DD", err)

    def test_pay_extra_sends_today_date_variable(self):
        code, out, _ = self.run_cli("bills", "pay-extra", "--bill", B_ELEC, "--transaction", TXN1, "--yes")
        self.assertEqual(code, 0, out)
        sent = [c for c in self.gql_calls() if c["payload"].get("operationName") == "CreateUnscheduledBillPayment"]
        self.assertEqual(sent[0]["payload"]["variables"]["input"],
                         {"billId": B_ELEC, "cashTransactionId": TXN1})
        self.assertRegex(sent[0]["payload"]["variables"]["date"], r"\d{4}-\d{2}-\d{2}")

    def test_derived_weekly_contribution_matches_web_ui(self):
        # $123.00/month weekly -> round(12300 * 84 / 365.25) = 2829 cents ($28.29).
        cents, derived = ops.per_contribution(12300, "WEEKLY", 1)
        self.assertEqual((cents, derived), (2829, True))
        cents, derived = ops.per_contribution(10000, "WEEKLY", 1, reported=2300)
        self.assertEqual((cents, derived), (2300, False))
        self.assertEqual(ops.per_contribution(8000, "MONTHLY", 1)[0], 8000)



class TestTimeZone(unittest.TestCase):
    def test_crew_tz_override(self):
        with unittest.mock.patch.dict(os.environ, {"CREW_TZ": "Pacific/Honolulu"}):
            self.assertEqual(ops.local_tz().key, "Pacific/Honolulu")

    def test_unknown_crew_tz_falls_back_to_utc(self):
        with unittest.mock.patch.dict(os.environ, {"CREW_TZ": "Not/AZone"}):
            self.assertEqual(ops.local_tz(), ops.timezone.utc)

    def test_system_zone_when_crew_tz_unset(self):
        env = {k: v for k, v in os.environ.items() if k != "CREW_TZ"}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            tz = ops.local_tz()
            self.assertIsNotNone(tz.utcoffset(ops.datetime.now()))

    def test_zone_name_from_localtime_when_tzinfo_has_no_key(self):
        env = {k: v for k, v in os.environ.items() if k != "CREW_TZ"}

        class _Fixed:
            def astimezone(self):
                return self

            tzinfo = ops.timezone.utc

        class _Clock:
            @staticmethod
            def now(tz=None):
                return _Fixed()

        with unittest.mock.patch.dict(os.environ, env, clear=True), \
                unittest.mock.patch.object(ops, "datetime", _Clock), \
                unittest.mock.patch("os.path.realpath", return_value="/usr/share/zoneinfo/Pacific/Honolulu"):
            self.assertEqual(ops.local_tz().key, "Pacific/Honolulu")

    def test_utc_when_system_zone_cannot_be_determined(self):
        env = {k: v for k, v in os.environ.items() if k != "CREW_TZ"}

        class _Bare:
            def astimezone(self):
                return self

            tzinfo = None

        class _Clock:
            @staticmethod
            def now(tz=None):
                return _Bare()

        with unittest.mock.patch.dict(os.environ, env, clear=True), \
                unittest.mock.patch.object(ops, "datetime", _Clock), \
                unittest.mock.patch("os.path.realpath", side_effect=OSError("missing")):
            self.assertEqual(ops.local_tz(), ops.timezone.utc)


if __name__ == "__main__":
    unittest.main()
