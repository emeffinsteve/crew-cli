import { readdir, readFile, writeFile, stat, rm } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

async function walk(dir, out = []) {
  const entries = await readdir(dir, { withFileTypes: true });
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) await walk(full, out);
    else out.push(full);
  }
  return out;
}

function textFromMain(html) {
  const main = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i);
  const chunk = main ? main[1] : html;
  const title = (chunk.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i) || [, ""])[1]
    .replace(/<[^>]+>/g, "")
    .replace(/\s+/g, " ")
    .trim();
  const body = chunk
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/<style[\s\S]*?<\/style>/gi, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&#39;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .replace(/[ \t]{2,}/g, " ")
    .trim();
  return `---\nunofficial: true\nsnapshot: 2026-12-05\n---\n\n# ${title || "Crew API docs"}\n\n${body}\n`;
}

export function mdTwins() {
  return {
    name: "md-twins",
    hooks: {
      "astro:build:done": async ({ dir }) => {
        const root = fileURLToPath(dir);
        const files = await walk(root);
        for (const file of files) {
          if (!file.endsWith(`${path.sep}index.html`) && path.basename(file) !== "404.html") continue;
          const dir = path.dirname(file);
          const mdPath = file.endsWith("404.html")
            ? file.replace(/404\.html$/, "404.md")
            : path.resolve(dir) === path.resolve(root)
              ? path.join(root, "index.md")
              : path.join(path.dirname(dir), `${path.basename(dir)}.md`);
          try {
            const info = await stat(mdPath);
            if (info.isDirectory()) await rm(mdPath, { recursive: true });
            else continue;
          } catch {
            /* write it */
          }
          const html = await readFile(file, "utf8");
          await writeFile(mdPath, textFromMain(html));
        }
      },
    },
  };
}
