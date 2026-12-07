export interface ParsedVar {
  name: string;
  type: string;
  required: boolean;
}

export interface ParsedOp {
  name: string;
  kind: "query" | "mutation";
  variables: string;
  args: ParsedVar[];
  returns: string;
  roots: string[];
  published: boolean;
  cli: boolean;
  cliCommand: string;
  checked: string;
  tested: boolean;
  implemented: boolean;
  section: string;
  domain: string;
}

function cells(line: string): string[] {
  const parts = line.split("|").slice(1, -1);
  return parts.map((c) => c.trim().replace(/^`+|`+$/g, "").trim());
}

export function parseVars(raw: string): ParsedVar[] {
  const t = raw.trim().replace(/`/g, "");
  if (!t || t.toLowerCase() === "none") return [];
  return t.split(",").map((part) => {
    const s = part.trim();
    const m = s.match(/^\$?([A-Za-z_][A-Za-z0-9_]*)\s*(?::\s*(.+))?$/);
    if (!m) return { name: s.replace(/^\$/, ""), type: "", required: false };
    const type = (m[2] || "").replace(/`/g, "").replace(/\s*\([^)]*\)/g, "").trim();
    return { name: m[1], type, required: type.endsWith("!") };
  });
}

function rootsOf(returns: string): string[] {
  return returns
    .split(",")
    .map((s) => s.trim().replace(/`/g, ""))
    .filter(Boolean);
}

function flags(checked: string): { tested: boolean; implemented: boolean } {
  const c = checked.toLowerCase();
  return {
    tested: c.includes("verified live") || /\bused\b/.test(c),
    implemented: c.includes("implemented"),
  };
}

function publishedWeb(cell: string): boolean {
  return cell.toLowerCase().includes("published root field");
}

function publishedCli(cell: string): boolean {
  const c = cell.toLowerCase();
  if (c.startsWith("yes")) return true;
  return false;
}

const CLI_KIND: Record<string, "query" | "mutation"> = {
  CurrentUser: "query",
  AllAccounts: "query",
  AccountsTile: "query",
  AutopilotPlanOverview: "query",
  ReserveBalanceOverviewTile: "query",
  AutopilotReserveProjectionScreen: "query",
  BillDetailsScreen: "query",
  PocketPlanScreen: "query",
  ExistingPocketAllocation: "query",
  BudgetIncomeScreen: "query",
  PaycheckFundingPlanDetails: "query",
  ActivityList: "query",
  ActivityDetail: "query",
  TransferScreen: "query",
  CreateUnscheduledBillPayment: "mutation",
  AttachVirtualDebitCardToBill: "mutation",
  CardsList: "query",
  AssignTransactionToBillPaymentByDate: "mutation",
  UnassignTransactionFromBill: "mutation",
  ArchiveBill: "mutation",
  UpdateBill: "mutation",
  InitiateTransferRuth: "mutation",
  CreatePocketAllocation: "mutation",
  UpdatePocketAllocation: "mutation",
  DeletePocketAllocation: "mutation",
};

const CLI_DOMAIN: Record<string, string> = {
  CurrentUser: "Accounts and pockets",
  AllAccounts: "Accounts and pockets",
  AccountsTile: "Accounts and pockets",
  ActivityList: "Transactions",
  ActivityDetail: "Transactions",
  TransferScreen: "Transfers",
  UnassignTransactionFromBill: "Autopilot: bills and reserve",
  AutopilotReserveProjectionScreen: "Autopilot: bills and reserve",
  PocketPlanScreen: "Autopilot: pocket plan",
  ArchiveBill: "Autopilot: bills and reserve",
  InitiateTransferRuth: "Transfers",
  CreateUnscheduledBillPayment: "Autopilot: bills and reserve",
  AssignTransactionToBillPaymentByDate: "Autopilot: bills and reserve",
  UpdateBill: "Autopilot: bills and reserve",
  BillDetailsScreen: "Autopilot: bills and reserve",
  AutopilotPlanOverview: "Autopilot: bills and reserve",
  ReserveBalanceOverviewTile: "Autopilot: bills and reserve",
  CreatePocketAllocation: "Autopilot: pocket plan",
  UpdatePocketAllocation: "Autopilot: pocket plan",
  DeletePocketAllocation: "Autopilot: pocket plan",
  ExistingPocketAllocation: "Autopilot: pocket plan",
  BudgetIncomeScreen: "Autopilot: income plan",
  PaycheckFundingPlanDetails: "Autopilot: income plan",
};

function domainFor(section: string, name: string, roots: string[]): string {
  if (CLI_DOMAIN[name]) return CLI_DOMAIN[name];
  const root = roots.join(" ");
  if (/initiateTransfer|initiateMultiTransfer|cancelTransfer/.test(root) || /Transfer/.test(name)) {
    if (/FundingPlan|FundingEvent|Paycheck/.test(name)) return "Autopilot: income plan";
    return "Transfers";
  }
  if (section.startsWith("Pocket plan")) return "Autopilot: pocket plan";
  if (section.startsWith("Income")) return "Autopilot: income plan";
  if (section.startsWith("Bills") || section.startsWith("Autopilot")) return "Autopilot: bills and reserve";
  if (section.startsWith("Cards")) return "Cards and wallets";
  if (section.startsWith("Pockets")) {
    if (/Transaction|Dispute|Receipt|Gift|Spend|Overspending|Visibility|Undo|Merchant/.test(name)) {
      return "Transactions";
    }
    return "Accounts and pockets";
  }
  if (section.startsWith("Home")) return "Accounts and pockets";
  if (/Chat|chat/.test(name)) return "Chat";
  if (/Document|Statement|InterestIncome|ViewSad/.test(name)) return "Documents and statements";
  if (/Family|Beneficiary|Partner|Referral|Invite|Allowance|Kids/.test(name)) return "Family";
  if (/Debit|Card/.test(name)) return "Cards and wallets";
  if (/Payment|Recipient|Payee/.test(name)) return "Recipients and payments";
  return "Account setup and compliance";
}

export function parseOperations(markdown: string): ParsedOp[] {
  const lines = markdown.split("\n");
  let section = "";
  let mode: "none" | "web" | "cli" = "none";
  const byName = new Map<string, ParsedOp>();
  const order: string[] = [];

  const touch = (op: ParsedOp) => {
    if (!byName.has(op.name)) order.push(op.name);
    byName.set(op.name, op);
  };

  for (const line of lines) {
    if (line.startsWith("### ")) {
      section = line.slice(4).trim();
      mode = "none";
      continue;
    }
    if (line.startsWith("| Operation |")) {
      mode = "web";
      continue;
    }
    if (line.startsWith("| CLI command |")) {
      mode = "cli";
      continue;
    }
    if (!line.startsWith("|")) {
      mode = "none";
      continue;
    }
    if (/^\|\s*-+/.test(line)) continue;
    const c = cells(line);
    if (mode === "web" && c.length >= 7) {
      const [name, kindRaw, variables, returns, publishedCell, cliCell, checked] = c;
      if (!name || name === "Operation") continue;
      const kind = kindRaw === "mutation" ? "mutation" : "query";
      const roots = rootsOf(returns);
      const f = flags(checked);
      const prev = byName.get(name);
      touch({
        name,
        kind,
        variables,
        args: parseVars(variables),
        returns,
        roots,
        published: publishedWeb(publishedCell),
        cli: cliCell.toLowerCase().startsWith("yes") || Boolean(prev?.cliCommand),
        cliCommand: prev?.cliCommand || "",
        checked,
        tested: f.tested,
        implemented: f.implemented,
        section,
        domain: domainFor(section, name, roots),
      });
    } else if (mode === "cli" && c.length >= 6) {
      const [command, name, root, variables, publishedCell, checked] = c;
      if (!name || name === "Operation") continue;
      const roots = rootsOf(root);
      const f = flags(checked);
      const prev = byName.get(name);
      const kind = prev?.kind || CLI_KIND[name] || "query";
      touch({
        name,
        kind,
        variables: prev?.variables || variables,
        args: parseVars(prev?.variables || variables),
        returns: prev?.returns || root,
        roots: prev?.roots.length ? prev.roots : roots,
        published: prev ? prev.published : publishedCli(publishedCell),
        cli: true,
        cliCommand: command,
        checked: prev?.checked || checked,
        tested: prev ? prev.tested || f.tested : f.tested,
        implemented: prev ? prev.implemented || f.implemented : f.implemented,
        section: prev?.section || "CLI",
        domain: prev?.domain || domainFor("CLI", name, roots),
      });
    }
  }

  return order.map((name) => byName.get(name)!);
}
