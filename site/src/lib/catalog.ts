import fs from "node:fs";
import path from "node:path";
import { parse as parseYaml } from "yaml";
import { parseOperations, type ParsedOp, type ParsedVar } from "./parse-operations";
import { SNAPSHOT, VERIFIED } from "./paths";

export type Evidence = "official" | "tested" | "captured" | "inferred" | "unknown";

export interface FieldRow {
  name: string;
  type: string;
  required?: string;
  description: string;
  evidence: Evidence;
}

export interface BeforeRow {
  label: string;
  text: string;
  evidence?: Evidence;
}

export interface RelatedLink {
  href: string;
  title: string;
  body: string;
}

export interface ExampleBlock {
  query?: string;
  variables?: string;
  response?: string;
  cli?: string;
  warn?: boolean;
  rest?: { path: string; body: string; auth?: boolean };
}

export interface Desc {
  summary?: string;
  title?: string;
  money_moving?: boolean;
  money_from_name?: boolean;
  before?: BeforeRow[];
  arguments?: FieldRow[];
  returns?: FieldRow[];
  errors?: { saw: string; text: string }[];
  example?: ExampleBlock;
  related?: RelatedLink[];
  signature?: string;
  guide?: string;
  note?: string;
}

export interface Operation extends ParsedOp {
  title: string;
  summary: string;
  money: boolean;
  moneyFromName: boolean;
  desc: Desc;
  href: string;
  evidenceChips: Evidence[];
}

const MONEY_ROOTS = new Set([
  "initiateTransfer",
  "initiateMultiTransfer",
  "cancelTransfer",
  "topUpBillReserve",
  "undoCashTransaction",
]);

const repoRoot = path.resolve(process.cwd(), "..");

let cache: Operation[] | null = null;

export function loadOperations(): Operation[] {
  if (cache) return cache;
  const markdown = fs.readFileSync(path.join(repoRoot, "docs/api-operations.md"), "utf8");
  const parsed = parseOperations(markdown);
  if (parsed.length < 140) {
    throw new Error(`operation index parsed ${parsed.length} rows; expected at least 140`);
  }
  const yamlPath = path.join(repoRoot, "site/src/content/operations.yaml");
  const overlay = parseYaml(fs.readFileSync(yamlPath, "utf8")) as Record<string, Desc>;
  const known = new Set(parsed.map((op) => op.name));
  for (const key of Object.keys(overlay || {})) {
    if (key.startsWith("$")) continue;
    if (!known.has(key)) {
      throw new Error(`operations.yaml key ${key} is not in docs/api-operations.md`);
    }
  }
  cache = parsed.map((op) => decorate(op, overlay?.[op.name] || {}));
  return cache;
}

export function operationByName(name: string): Operation | undefined {
  return loadOperations().find((op) => op.name === name || op.title === name);
}

function prettyCli(command: string): string {
  const text = command.replace(/`/g, "").replace(/\s+/g, " ").trim();
  if (!text) return "";
  return text
    .split(",")
    .map((part) => {
      let p = part.trim();
      if (!p) return "";
      if (/^(and|or)\b/i.test(p)) return p;
      if (!p.startsWith("crew ")) p = `crew ${p}`;
      return p;
    })
    .filter(Boolean)
    .join(", ");
}

function decorate(op: ParsedOp, desc: Desc): Operation {
  const moneyFromName = !desc.money_moving && op.roots.some((r) => MONEY_ROOTS.has(r));
  const money = Boolean(desc.money_moving) || moneyFromName;
  const chips: Evidence[] = [];
  if (op.published) chips.push("official");
  if (op.tested) chips.push("tested");
  if (!op.published) chips.push("captured");
  const title = desc.title || (op.roots.length === 1 && uniqueRoot(op) ? op.roots[0] : op.name);
  return {
    ...op,
    cliCommand: prettyCli(op.cliCommand),
    title,
    summary: desc.summary || defaultSummary(op, moneyFromName),
    money,
    moneyFromName: money && !desc.money_moving,
    desc,
    href: `reference/operations/${op.name}/`,
    evidenceChips: chips,
  };
}

function uniqueRoot(op: ParsedOp): boolean {
  // Filled after first pass? Called during map, so compute from the op only.
  // Shared roots are listed here so the title stays the operation name.
  const shared = new Set([
    "currentUser",
    "node",
    "updateUserFlag",
    "updateFamilyFlag",
  ]);
  return op.roots.length === 1 && !shared.has(op.roots[0]);
}

function defaultSummary(op: ParsedOp, moneyFromName: boolean): string {
  const root = op.roots.join(", ") || "its root field";
  const where = op.published
    ? "Crew's December 4, 2026 docs list this root field."
    : "This root field was not in that published list.";
  let ran: string;
  if (op.tested) ran = "This CLI has run it.";
  else if (op.implemented) ran = "This CLI can send it. A live confirmation was not recorded.";
  else if (op.cli) ran = "This CLI calls it.";
  else ran = "The query text was copied from the web app. This CLI does not call it.";
  const kind = op.kind === "query" ? `Reads ${root}.` : `Calls ${root}.`;
  const money = moneyFromName
    ? " The money-moving label is from the name, not from a live test."
    : "";
  return `${kind} ${where} ${ran}${money}`;
}

export function splitName(name: string): string {
  return name
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/_/g, " ");
}

export function argumentRows(op: Operation): FieldRow[] {
  if (op.desc.arguments?.length) return op.desc.arguments;
  if (!op.args.length) {
    return [
      {
        name: "(none)",
        type: "",
        required: "No",
        description: "This operation takes no variables in the index.",
        evidence: op.published ? "official" : "captured",
      },
    ];
  }
  return op.args.map((arg) => rowFromVar(arg, op));
}

function rowFromVar(arg: ParsedVar, op: Operation): FieldRow {
  const evidence: Evidence = op.tested ? "tested" : op.published ? "official" : "captured";
  const typeKnown = Boolean(arg.type);
  return {
    name: arg.name,
    type: arg.type || "(type not in the index)",
    required: arg.required ? "Yes" : typeKnown ? "No" : "",
    description: typeKnown
      ? "Recorded from the operation index. The fields inside an input type are listed only when this repository sends them."
      : "The index names this variable and does not record its type.",
    evidence: typeKnown ? evidence : "unknown",
  };
}

export function returnRows(op: Operation): FieldRow[] {
  if (op.desc.returns?.length) return op.desc.returns;
  return op.roots.map((root) => ({
    name: root,
    type: root === "node" ? "Node (Relay)" : "",
    description:
      root === "node"
        ? "Relay node(id:). The web app loads one object by id this way. The published root-query list did not include node."
        : "Top-level field this operation selects. Nested fields are not in the index unless a description was written for this operation.",
    evidence: (op.published ? "official" : "captured") as Evidence,
  }));
}

export function signatureOf(op: Operation): string {
  if (op.desc.signature) return op.desc.signature;
  const args = op.args
    .map((a) => `$${a.name}: ${a.type || "Unknown"}`)
    .join(", ");
  const head = args ? `${op.kind} ${op.name}(${args})` : `${op.kind} ${op.name}`;
  const fields = op.roots
    .map((root) => {
      const passed = op.args
        .filter((a) => a.name !== "date" || root !== "currentUser")
        .map((a) => `${a.name}: $${a.name}`)
        .join(", ");
      // Show the root call. Variable passing is only a sketch when we know types.
      if (root === "node" && op.args.some((a) => /id/i.test(a.name))) {
        const id = op.args.find((a) => /id/i.test(a.name))!;
        return `  ${root}(id: $${id.name})`;
      }
      if (passed && op.roots.length === 1 && op.args.every((a) => a.type)) {
        return `  ${root}(${op.args.map((a) => `${a.name}: $${a.name}`).join(", ")})`;
      }
      return `  ${root}`;
    })
    .join("\n");
  return `${head} {\n${fields}\n}`;
}

export function defaultExample(op: Operation): ExampleBlock {
  if (op.desc.example) return op.desc.example;
  const cli = op.cliCommand
    ? op.cliCommand.startsWith("crew ")
      ? op.cliCommand
      : `crew ${op.cliCommand}`
    : undefined;
  return {
    query: signatureOf(op),
    cli,
    warn: op.money && op.tested,
  };
}

export const DOMAIN_ORDER = [
  "Accounts and pockets",
  "Autopilot: pocket plan",
  "Autopilot: income plan",
  "Autopilot: bills and reserve",
  "Transactions",
  "Transfers",
  "Cards and wallets",
  "Recipients and payments",
  "Family",
  "Documents and statements",
  "Chat",
  "Account setup and compliance",
];

export function operationsByDomain(): { domain: string; ops: Operation[] }[] {
  const ops = loadOperations();
  return DOMAIN_ORDER.map((domain) => ({
    domain,
    ops: ops.filter((op) => op.domain === domain).sort((a, b) => a.name.localeCompare(b.name)),
  })).filter((g) => g.ops.length);
}

export function counts() {
  const ops = loadOperations();
  return {
    total: ops.length,
    queries: ops.filter((o) => o.kind === "query").length,
    mutations: ops.filter((o) => o.kind === "mutation").length,
    published: ops.filter((o) => o.published).length,
    tested: ops.filter((o) => o.tested).length,
    captured: ops.filter((o) => !o.published).length,
    cli: ops.filter((o) => o.cli).length,
    money: ops.filter((o) => o.money).length,
  };
}

export const META = { snapshot: SNAPSHOT, verified: VERIFIED };

export interface TypeDoc {
  name: string;
  kind: "input" | "enum" | "scalar";
  description: string;
  evidence: Evidence;
  fields: FieldRow[];
  values: { name: string; description: string; evidence: Evidence }[];
  usedBy: { name: string; href: string }[];
}

const ENUMS: Record<string, TypeDoc["values"]> = {
  SubaccountType: [
    ["BILL", "Bill pocket."],
    ["BILL_RESERVE", "Bill reserve pocket."],
    ["CREDIT", "Credit pocket."],
    ["CREDIT_RESERVE", "Credit reserve pocket."],
    ["SAVINGS", "Savings pocket."],
    ["SPENDING", "Spending pocket. Groceries is the example."],
  ].map(([name, description]) => ({ name, description, evidence: "captured" as Evidence })),
  ScheduleFrequency: [
    ["WEEKLY", "The CLI derives a weekly contribution as monthly × 84 × interval / 365.25 cents."],
    ["DAILY", "Derived as monthly × 12 × interval / 365.25."],
    ["MONTHLY", "Derived as monthly × interval."],
    ["BIMONTHLY", "Derived as monthly / 2 × interval."],
  ].map(([name, description]) => ({ name, description, evidence: "captured" as Evidence })),
};

export function collectTypes(): TypeDoc[] {
  const ops = loadOperations();
  const map = new Map<string, TypeDoc>();
  const ensure = (name: string, kind: TypeDoc["kind"], description: string, evidence: Evidence) => {
    let row = map.get(name);
    if (!row) {
      row = { name, kind, description, evidence, fields: [], values: ENUMS[name] ? [...ENUMS[name]] : [], usedBy: [] };
      map.set(name, row);
    }
    return row;
  };
  ensure(
    "Date",
    "scalar",
    "A calendar date, YYYY-MM-DD, with no time and no zone. Do not convert it.",
    "tested",
  );
  ensure(
    "ID",
    "scalar",
    "An opaque Relay global id. Pass it back whole. This site's examples use placeholders such as example-groceries, not real ids.",
    "tested",
  );
  for (const [name, values] of Object.entries(ENUMS)) {
    const row = ensure(
      name,
      "enum",
      "Values this CLI sends or derives. The published enum may contain more. Those extra names are not copied here.",
      "captured",
    );
    row.values = values;
  }
  for (const op of ops) {
    const link = { name: op.name, href: op.href };
    for (const arg of op.args) {
      const raw = arg.type.replace(/[[\]!]/g, "");
      if (!raw || raw === "Unknown" || raw === "ID" || raw === "String" || raw === "Int" || raw === "Boolean") continue;
      const kind: TypeDoc["kind"] = raw.endsWith("Input") ? "input" : ENUMS[raw] ? "enum" : "input";
      const row = ensure(
        raw,
        kind,
        kind === "enum"
          ? "Named in the operation index."
          : "Named in the operation index. Fields below are the ones this repository sends or describes. Other fields may exist.",
        op.published ? "official" : "captured",
      );
      if (!row.usedBy.some((u) => u.name === op.name)) row.usedBy.push(link);
      if (arg.name === "input" && op.desc.arguments) {
        for (const field of op.desc.arguments) {
          if (!field.name.startsWith("input.")) continue;
          const fname = field.name.slice("input.".length);
          if (!row.fields.some((f) => f.name === fname)) {
            row.fields.push({ ...field, name: fname });
          }
        }
      }
    }
    if (op.desc.arguments) {
      for (const field of op.desc.arguments) {
        if (ENUMS[field.type]) {
          const row = ensure(field.type, "enum", "Named by a described argument.", "captured");
          if (!row.usedBy.some((u) => u.name === op.name)) row.usedBy.push(link);
        }
      }
    }
  }
  return [...map.values()].sort((a, b) => a.name.localeCompare(b.name));
}
