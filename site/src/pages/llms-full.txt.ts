import type { APIRoute } from "astro";
import fs from "node:fs";
import { getCollection } from "astro:content";
import { loadOperations } from "../lib/catalog";
import { operationMarkdown } from "../lib/op-markdown";

function clean(file: string | undefined): string {
  if (!file) return "";
  return fs
    .readFileSync(file, "utf8")
    .split("\n")
    .filter((line) => !line.startsWith("import "))
    .join("\n");
}

export const GET: APIRoute = async () => {
  const guides = await getCollection("guides");
  const concepts = await getCollection("concepts");
  const parts = [
    "# Crew API docs, full text (unofficial)",
    "",
    "Not Crew's documentation. Example data is fictional.",
    "",
  ];
  for (const entry of [...concepts, ...guides]) {
    parts.push(clean(entry.filePath), "");
  }
  for (const op of loadOperations()) {
    parts.push(operationMarkdown(op), "");
  }
  return new Response(parts.join("\n"), {
    headers: { "Content-Type": "text/plain; charset=utf-8" },
  });
};
