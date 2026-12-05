import type { APIRoute } from "astro";
import { getCollection } from "astro:content";
import { counts, operationsByDomain } from "../lib/catalog";
import { SNAPSHOT } from "../lib/paths";

export const GET: APIRoute = async () => {
  const c = counts();
  const guides = (await getCollection("guides")).sort((a, b) => a.data.order - b.data.order);
  const concepts = (await getCollection("concepts")).sort((a, b) => a.data.order - b.data.order);
  const base = "https://emeffinsteve.github.io/crew-cli";
  const lines = [
    "# Crew API docs (unofficial)",
    "",
    "> Community documentation for Crew's GraphQL API, maintained next to crew-cli. Not written or endorsed by Crew or Bangor Savings Bank. The API is POST https://api.trycrew.com/willow/graphql with a bearer token. Login is SMS then email at https://api.trycrew.com/willow/auth.",
    "",
    "Evidence labels: Official (in Crew's Dec 4, 2026 docs snapshot), Tested (this CLI ran it), Captured (copied from the web app, not run), Inferred (a reading of the name), Unknown (only Crew knows). Money-moving calls are marked. There is no sandbox and no idempotency key on initiateTransfer.",
    "",
    `Snapshot ${SNAPSHOT}. ${c.total} indexed operations, ${c.published} with a published root field, ${c.tested} run by this CLI.`,
    "",
    "## Start",
    `- [Home](${base}/): what this site is`,
    `- [Install the CLI](${base}/install/): one command on macOS, Windows, and Linux. The scripts are ${base}/install.sh and ${base}/install.ps1. pipx, uv, and a source checkout are on the same page.`,
    `- [Quickstart](${base}/start/): sign in and read balances`,
    "",
    "## Guides",
    ...guides.map((entry) => `- [${entry.data.title}](${base}/guides/${entry.id}/): ${entry.data.summary}`),
    "",
    "## Concepts",
    ...concepts.map((entry) => `- [${entry.data.title}](${base}/concepts/${entry.id}/): ${entry.data.summary}`),
    "",
    "## Reference",
    `- [All operations](${base}/reference/)`,
    `- [Errors](${base}/reference/errors/)`,
    `- [Limits](${base}/reference/limits/)`,
    `- [Knowledge matrix](${base}/knowledge/)`,
    "",
  ];
  for (const group of operationsByDomain()) {
    lines.push(`### ${group.domain}`);
    for (const op of group.ops) {
      lines.push(`- [${op.title}](${base}/${op.href}): ${op.summary}`);
    }
    lines.push("");
  }
  lines.push("## Full text", "", `- [llms-full.txt](${base}/llms-full.txt)`);
  return new Response(lines.join("\n") + "\n", {
    headers: { "Content-Type": "text/plain; charset=utf-8" },
  });
};
