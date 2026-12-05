import fs from "node:fs";
import path from "node:path";

const root = path.resolve("..");
for (const name of ["install.sh", "install.ps1"]) {
  const from = path.join(root, name);
  const to = path.join("public", name);
  fs.copyFileSync(from, to);
}
