import { AUTH_URL, GQL_URL } from "./paths";

const SAVE = `# Save the rotated token before you read the body.
# The header value may or may not start with "Bearer". Keep the token, and send "Bearer <token>" next time.
token=$(grep -i '^authorization:' headers.txt | awk '{$1=""; sub(/^ /,""); print}' | tr -d '\\r')`;

export interface RestCall {
  path: string;
  body: string;
  auth?: boolean;
}

export function graphqlSamples(query: string, variables?: string, warn = false): Record<string, string> {
  const q = query.trim();
  const oneLine = q.replace(/\s+/g, " ");
  let vars: unknown = undefined;
  if (variables && variables.trim()) {
    vars = JSON.parse(variables);
  }
  const body = JSON.stringify(vars === undefined ? { query: oneLine } : { query: oneLine, variables: vars });
  const warnCurl = warn ? "# Moves real money. Check the amount first.\n" : "";
  const warnJs = warn ? "// Moves real money. Check the amount first.\n" : "";
  const warnPy = warn ? "# Moves real money. Check the amount first.\n" : "";
  const varJs = vars === undefined ? "" : `const variables = ${JSON.stringify(vars, null, 2)};\n`;
  const varPy = vars === undefined ? "" : `variables = ${JSON.stringify(vars, null, 2)}\n`;
  return {
    curl: `${warnCurl}curl -sS -D headers.txt ${GQL_URL} \\\n  -H "Authorization: Bearer $CREW_TOKEN" \\\n  -H "Content-Type: application/json" \\\n  -d '${body}'\n${SAVE}`,
    js: `${warnJs}const query = \`\n${q}\n\`;\n${varJs}const res = await fetch("${GQL_URL}", {\n  method: "POST",\n  headers: {\n    Authorization: "Bearer " + process.env.CREW_TOKEN,\n    "Content-Type": "application/json",\n  },\n  body: JSON.stringify({ query${vars === undefined ? "" : ", variables"} }),\n});\nprocess.env.CREW_TOKEN = (res.headers.get("authorization") || "").replace(/^Bearer\\s+/i, "");\nconsole.log(await res.json());`,
    python: `${warnPy}import os, requests\n\nquery = """\n${q}\n"""\n${varPy}res = requests.post(\n    "${GQL_URL}",\n    headers={"Authorization": "Bearer " + os.environ["CREW_TOKEN"]},\n    json={"query": query${vars === undefined ? "" : ", \"variables\": variables"}},\n)\nos.environ["CREW_TOKEN"] = res.headers.get("authorization", "").removeprefix("Bearer ").removeprefix("bearer ")\nprint(res.json())`,
    graphql: q,
  };
}

export function restSamples(call: RestCall): Record<string, string> {
  const url = `${AUTH_URL}${call.path.startsWith("/") ? call.path : `/${call.path}`}`;
  const auth = call.auth ? `  -H "Authorization: Bearer $CREW_TOKEN" \\\n` : "";
  const authJs = call.auth ? `Authorization: "Bearer " + process.env.CREW_TOKEN, ` : "";
  const authPy = call.auth ? `    headers={"Authorization": "Bearer " + os.environ["CREW_TOKEN"]},\n` : "";
  return {
    curl: `curl -sS -D headers.txt ${url} \\\n${auth}  -H "Content-Type: application/json" \\\n  -d '${call.body}'\n${SAVE}`,
    js: `const res = await fetch("${url}", {\n  method: "POST",\n  headers: { ${authJs}"Content-Type": "application/json" },\n  body: JSON.stringify(${call.body}),\n});\nprocess.env.CREW_TOKEN = (res.headers.get("authorization") || "").replace(/^Bearer\\s+/i, "");\nconsole.log(res.status, await res.text());`,
    python: `import os, requests\n\nres = requests.post(\n    "${url}",\n${authPy}    json=${call.body},\n)\nos.environ["CREW_TOKEN"] = res.headers.get("authorization", "").removeprefix("Bearer ").removeprefix("bearer ")\nprint(res.status_code, res.text)`,
  };
}
