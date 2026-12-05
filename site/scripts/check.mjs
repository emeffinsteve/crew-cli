import { readdir, readFile, stat } from "node:fs/promises";
import path from "node:path";

const dist = path.resolve("dist");
const banned = [
  "crew whoami",
  "phone_number",
  "scheduledFor",
  "https://api.trycrew.com/graphql",
  "https://api.trycrew.com/auth/",
  "github.com/example/crew-cli",
];

async function walk(dir, out = []) {
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) await walk(full, out);
    else out.push(full);
  }
  return out;
}

function decode(href) {
  try {
    return decodeURI(href);
  } catch {
    return href;
  }
}

const files = await walk(dist);
const htmlFiles = files.filter((file) => file.endsWith(".html"));
const problems = [];

for (const file of htmlFiles) {
  const html = await readFile(file, "utf8");
  for (const word of banned) {
    if (html.includes(word)) problems.push(`${path.relative(dist, file)} contains ${word}`);
  }
  const hrefs = [...html.matchAll(/\s(?:href|src)="([^"]+)"/g)].map((match) => match[1]);
  for (const raw of hrefs) {
    if (!raw || raw.startsWith("#") || raw.startsWith("mailto:") || raw.startsWith("data:")) continue;
    const href = decode(raw.split("#")[0]);
    if (!href.startsWith("/crew-cli")) continue;
    let rel = href.slice("/crew-cli".length);
    if (!rel || rel === "/") rel = "/index.html";
    const target = path.join(dist, rel);
    const candidates = [target];
    if (rel.endsWith("/")) candidates.push(path.join(target, "index.html"));
    else candidates.push(`${target}.html`, path.join(target, "index.html"));
    let ok = false;
    for (const candidate of candidates) {
      try {
        const info = await stat(candidate);
        if (info.isFile()) ok = true;
      } catch {
        /* keep looking */
      }
    }
    if (!ok) problems.push(`${path.relative(dist, file)} -> ${raw}`);
  }
}

const opPages = htmlFiles.filter((file) => file.includes(`${path.sep}reference${path.sep}operations${path.sep}`));
if (opPages.length < 140) problems.push(`only ${opPages.length} operation html files`);

if (problems.length) {
  console.error(problems.slice(0, 80).join("\n"));
  console.error(`${problems.length} problem(s)`);
  process.exit(1);
}
console.log(`link check ok (${htmlFiles.length} html files, ${opPages.length} operation pages)`);
