import {
  argumentRows,
  defaultExample,
  returnRows,
  signatureOf,
  type Operation,
} from "./catalog";
import { SNAPSHOT } from "./paths";

export function operationMarkdown(op: Operation): string {
  const args = argumentRows(op);
  const returns = returnRows(op);
  const example = defaultExample(op);
  const lines = [
    "---",
    `title: ${op.title}`,
    `operation: ${op.name}`,
    `kind: ${op.kind}`,
    `evidence: ${op.evidenceChips.join(", ")}`,
    `money_moving: ${op.money}`,
    `published: ${op.published}`,
    `last_verified: ${SNAPSHOT}`,
    "---",
    "",
    `# ${op.title}`,
    "",
    op.summary,
    "",
    `Operation name: \`${op.name}\`. Domain: ${op.domain}.`,
    "",
    "## Signature",
    "",
    "```graphql",
    op.desc.signature || signatureOf(op),
    "```",
    "",
    "## Arguments",
    "",
    ...args.map((row) => `- \`${row.name}\` ${row.type} ${row.required || ""} (${row.evidence}). ${row.description}`),
    "",
    "## Returns",
    "",
    ...returns.map((row) => `- \`${row.name}\` ${row.type} (${row.evidence}). ${row.description}`),
    "",
  ];
  if (op.desc.note) lines.push(op.desc.note, "");
  if (example.cli) lines.push("## crew-cli", "", "```bash", example.cli, "```", "");
  if (example.query) lines.push("## Example operation", "", "```graphql", example.query, "```", "");
  if (example.variables) lines.push("```json", example.variables, "```", "");
  if (example.response) lines.push("Example data. Your ids and amounts will differ.", "", "```json", example.response, "```", "");
  if (op.cliCommand) lines.push(`CLI: \`${op.cliCommand}\``, "");
  lines.push(`Source snapshot ${SNAPSHOT}. Unofficial.`);
  return lines.join("\n");
}
