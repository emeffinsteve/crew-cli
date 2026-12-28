#!/usr/bin/env python3
"""Check Crew's published GraphQL docs for schema drift (example).

Fetches https://docs.trycrew.com/ (or reads a saved copy with --live-file),
extracts the docs version, root queries, root mutations (with deprecation),
types and fields, and compares them with a saved baseline snapshot.

  --baseline FILE       snapshot to compare against
  --save-snapshot FILE  write the current docs as a snapshot
  --queries-file FILE   a Python or GraphQL file (for example
                        src/crewcli/queries.py) whose operations are checked
                        against the current docs

Exit codes: 0 no drift, 1 drift found (including a CLI root or field removed
since the baseline), 2 usage or fetch error.
Standard library only. Nothing here touches a Crew account.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import urllib.request
from datetime import UTC, datetime
from html.parser import HTMLParser

DOCS_URL = "https://docs.trycrew.com/"
SNAPSHOT_FORMAT = "crew-docs-snapshot/1"


# ------------------------------------------------------------ HTML parsing

class _DocsParser(HTMLParser):
    """Collect operations and type definitions from a SpectaQL docs page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ops: dict[str, dict] = {}
        self.types: dict[str, dict] = {}
        self.section = None  # ("op"|"type", name)
        self.depth = 0
        self.section_depth = 0
        self.in_h2 = False
        self.h2_class = ""
        self.in_row = False
        self.row_class = ""
        self.row_cells: list[list[str]] = []
        self.in_cell = False
        self.in_prop_name = False
        self.in_prop_type = False
        self.cell_is_name = False
        self.cur_row = None
        self.in_args_table = False
        self.capture_reason = False
        self.in_thead = False
        self.in_header_row = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "section":
            self.depth += 1
            sid = a.get("id") or ""
            if self.section is None:
                m = re.match(r"(query|mutation)-(.+)$", sid)
                if m:
                    kind = m.group(1)
                    self.section = ("op", m.group(2))
                    self.section_depth = self.depth
                    self.ops[m.group(2)] = {"kind": kind, "deprecated": False, "deprecation_reason": None,
                                            "args": [], "returns": None}
                    return
                m = re.match(r"definition-(.+)$", sid)
                if m:
                    kinds = [c[len("definition-"):] for c in cls.split() if c.startswith("definition-")]
                    self.section = ("type", m.group(1))
                    self.section_depth = self.depth
                    self.types[m.group(1)] = {"kind": kinds[0] if kinds else "", "deprecated": False, "fields": {}}
                    return
        if self.section is None:
            return
        if tag == "h2":
            self.in_h2 = True
            self.h2_class = cls
        elif tag == "thead":
            self.in_thead = True
        elif tag == "tr":
            self.in_row = True
            self.in_header_row = self.in_thead
            self.row_class = cls
            self.cur_row = {"name": None, "type": None, "deprecated": "definition-deprecated" in cls,
                            "text": [], "reason": None, "args_row": "row-field-arguments" in cls}
        elif tag in ("td", "th") and self.in_row:
            self.in_cell = True
            if "definition-deprecated" in cls and self.cur_row is not None:
                self.cur_row["deprecated"] = True
        elif tag == "span" and "property-name" in cls:
            self.in_prop_name = True
        elif tag == "span" and "property-type" in cls:
            self.in_prop_type = True
        elif "deprecation-reason" in cls:
            self.capture_reason = True
            self.reason_buf = []
        if tag == "table":
            pass

    def handle_endtag(self, tag):
        if tag == "section":
            if self.section is not None and self.depth == self.section_depth:
                self.section = None
            self.depth -= 1
            return
        if self.section is None:
            return
        if tag == "h2":
            self.in_h2 = False
        elif tag == "span":
            self.in_prop_name = False
            self.in_prop_type = False
        elif tag in ("td", "th"):
            self.in_cell = False
        elif tag == "thead":
            self.in_thead = False
        elif tag == "tr" and self.in_row:
            self._finish_row()
            self.in_row = False
        if self.capture_reason and tag in ("div", "span"):
            self.capture_reason = False
            reason = re.sub(r"\s+", " ", "".join(self.reason_buf)).strip()
            kind, name = self.section
            if kind == "op" and self.ops[name]["deprecated"] and not self.ops[name]["deprecation_reason"]:
                self.ops[name]["deprecation_reason"] = reason or None
            elif kind == "type" and self.last_field:
                self.types[name]["fields"].get(self.last_field, {}).setdefault("deprecation_reason", reason or None)

    last_field = None

    def handle_data(self, data):
        if self.section is None:
            return
        if self.capture_reason:
            self.reason_buf.append(data)
        if self.in_row and self.cur_row is not None:
            if self.in_prop_name:
                self.cur_row["name"] = (self.cur_row["name"] or "") + data
            elif self.in_prop_type and self.cur_row["type"] is None or self.in_prop_type:
                self.cur_row["type"] = (self.cur_row["type"] or "") + data
            elif self.in_cell:
                self.cur_row["text"].append(data)

    def _finish_row(self):
        row = self.cur_row
        self.cur_row = None
        if not row or row["args_row"]:
            return
        kind, name = self.section
        field = (row["name"] or "").strip()
        if not field:
            text = "".join(row["text"]).strip()
            if kind == "type" and text and self.types[name]["kind"] == "enum" \
                    and not self.in_header_row:
                self.types[name]["fields"][text] = {"type": None, "deprecated": row["deprecated"]}
            return
        ftype = re.sub(r"\s+", "", row["type"] or "") or None
        if kind == "op":
            self.ops[name]["args"].append({"name": field, "type": ftype})
        else:
            self.types[name]["fields"][field] = {"type": ftype, "deprecated": row["deprecated"]}
            self.last_field = field
            if row["deprecated"]:
                self.types[name]["fields"][field]["deprecation_reason"] = None

    # deprecation on operations is read from the heading class
    def handle_startendtag(self, tag, attrs):
        pass


def parse_docs(html: str) -> dict:
    p = _DocsParser()
    p.feed(html)
    # Operation deprecation and return types from raw HTML, simpler than tracking nesting.
    for m in re.finditer(r'<section id="(query|mutation)-([^"]+)"(.*?)(?=<section id="|\Z)', html, re.DOTALL):
        name = m.group(2)
        body = m.group(3)
        if name not in p.ops:
            continue
        head = re.search(r'<h2 class="([^"]*operation-heading[^"]*)"', body)
        if head and "operation-deprecated" in head.group(1):
            p.ops[name]["deprecated"] = True
            reason = re.search(r'class="deprecation-reason">(.*?)</', body, re.DOTALL)
            if reason:
                p.ops[name]["deprecation_reason"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", reason.group(1))).strip()
        ret = re.search(r'operation-response.*?<p>(.*?)</p>', body, re.DOTALL)
        if ret:
            txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", ret.group(1))).strip()
            p.ops[name]["returns"] = re.sub(r"^Returns\s+(an?\s+)?", "", txt) or None
    version = re.search(r"Version:\s*<code>([^<]+)</code>", html)
    queries = {n: {k: v for k, v in o.items() if k != "kind"} for n, o in p.ops.items() if o["kind"] == "query"}
    mutations = {n: {k: v for k, v in o.items() if k != "kind"} for n, o in p.ops.items() if o["kind"] == "mutation"}
    return {
        "format": SNAPSHOT_FORMAT,
        "source": DOCS_URL,
        "captured_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "version": version.group(1).strip() if version else None,
        "queries": queries,
        "mutations": mutations,
        "types": p.types,
    }


def fetch_docs(url: str, timeout: int = 60) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "crew-cli-schema-drift-example"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def normalize_snapshot(data: dict) -> dict:
    """Accept this tool's snapshot or an older parsed-docs JSON with field lists."""
    out = dict(data)
    types = {}
    for name, t in (data.get("types") or {}).items():
        fields = t.get("fields") if isinstance(t, dict) else None
        if isinstance(fields, list):
            fields = {f["name"]: {"type": f.get("type"), "deprecated": bool(f.get("deprecated_cls"))}
                      for f in fields if isinstance(f, dict) and f.get("name")}
        types[name] = {"kind": (t or {}).get("kind", ""), "fields": fields or {}}
    out["types"] = types
    for key in ("queries", "mutations"):
        ops = {}
        for name, o in (data.get(key) or {}).items():
            o = o if isinstance(o, dict) else {}
            ops[name] = {"deprecated": bool(o.get("deprecated")), "args": o.get("args") or [],
                         "returns": o.get("returns") or o.get("response")}
        out[key] = ops
    return out


# ------------------------------------------------------------ diff

def operation_signature(op: dict) -> tuple:
    args = tuple(sorted((str(a.get("name")), re.sub(r"\s+", "", str(a.get("type") or "")))
                        for a in op.get("args") or [] if isinstance(a, dict)))
    ret = op.get("returns")
    ret = re.sub(r"^Returns\s+(an?\s+)?", "", str(ret)).strip() if ret else ""
    ret = re.sub(r"\s+", "", ret)
    return args, ret


def describe_signature(sig: tuple) -> str:
    args, ret = sig
    return "(" + ", ".join(f"{n}: {t}" for n, t in args) + ") -> " + (ret or "?")


def diff_snapshots(base: dict, live: dict) -> dict:
    changes: dict[str, list] = {
        "queries_removed": [], "queries_added": [],
        "mutations_removed": [], "mutations_added": [],
        "types_removed": [], "types_added": [],
        "fields_removed": [], "fields_added": [], "fields_changed": [],
        "operations_changed": [],
        "newly_deprecated": [],
    }
    for key in ("queries", "mutations"):
        b, lv = set(base[key]), set(live[key])
        changes[f"{key}_removed"] = sorted(b - lv)
        changes[f"{key}_added"] = sorted(lv - b)
        for n in sorted(b & lv):
            if live[key][n]["deprecated"] and not base[key][n]["deprecated"]:
                changes["newly_deprecated"].append(f"{key[:-1]} {n}")
            bsig, lsig = operation_signature(base[key][n]), operation_signature(live[key][n])
            if bsig != lsig:
                changes["operations_changed"].append({"operation": f"{key[:-1]} {n}",
                                                      "from": describe_signature(bsig),
                                                      "to": describe_signature(lsig)})
    bt, lt = set(base["types"]), set(live["types"])
    changes["types_removed"] = sorted(bt - lt)
    changes["types_added"] = sorted(lt - bt)
    for t in sorted(bt & lt):
        bf, lf = base["types"][t]["fields"], live["types"][t]["fields"]
        for f in sorted(set(bf) - set(lf)):
            changes["fields_removed"].append(f"{t}.{f}")
        for f in sorted(set(lf) - set(bf)):
            changes["fields_added"].append(f"{t}.{f}")
        for f in sorted(set(bf) & set(lf)):
            if (bf[f].get("type") or None) != (lf[f].get("type") or None) and bf[f].get("type") and lf[f].get("type"):
                changes["fields_changed"].append({"field": f"{t}.{f}", "from": bf[f].get("type"), "to": lf[f].get("type")})
            if lf[f].get("deprecated") and not bf[f].get("deprecated"):
                changes["newly_deprecated"].append(f"{t}.{f}")
    changes["has_drift"] = any(changes[k] for k in changes if k != "has_drift")
    changes["breaking"] = bool(changes["queries_removed"] or changes["mutations_removed"]
                               or changes["types_removed"] or changes["fields_removed"] or changes["fields_changed"]
                               or changes["operations_changed"])
    return changes


# ------------------------------------------------------------ CLI queries

GQL_START = re.compile(r"^\s*(query|mutation|subscription|fragment)\b")


def _literal_strings(node, env: dict[str, str]) -> list[str]:
    """Evaluate simple string expressions: literals, names, +, and % formatting."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.Name):
        return [env[node.id]] if node.id in env else []
    if isinstance(node, ast.BinOp):
        left = _literal_strings(node.left, env)
        if isinstance(node.op, ast.Add):
            right = _literal_strings(node.right, env)
            return [a + b for a in left for b in right]
        if isinstance(node.op, ast.Mult):
            seq, count = node.left, node.right
            if isinstance(node.left, ast.Constant):
                seq, count = node.right, node.left
            if isinstance(seq, ast.Tuple) and isinstance(count, ast.Constant) and isinstance(count.value, int):
                vals = []
                for e in seq.elts:
                    got = _literal_strings(e, env)
                    vals.append(got[0] if got else "")
                return vals * count.value
            return []
        if isinstance(node.op, ast.Mod) and left:
            if isinstance(node.right, ast.Tuple):
                args = node.right.elts
            elif isinstance(node.right, ast.BinOp):
                vals = _literal_strings(node.right, env)
                args = None
            else:
                args = [node.right]
            if args is not None:
                vals = []
                for a in args:
                    got = _literal_strings(a, env)
                    vals.append(got[0] if got else "")
            try:
                return [left[0] % (tuple(vals) if len(vals) != 1 or "%(" in left[0] else vals[0])]
            except (TypeError, ValueError, KeyError):
                return left
    if isinstance(node, ast.Tuple):
        return []
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            got = _literal_strings(v.value, env) if isinstance(v, ast.FormattedValue) else _literal_strings(v, env)
            parts.append(got[0] if got else "")
        return ["".join(parts)]
    return []


def extract_documents(path: str) -> list[str]:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not path.endswith(".py"):
        return [text]
    tree = ast.parse(text)
    env: dict[str, str] = {}
    docs = []
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            vals = _literal_strings(stmt.value, env)
            if vals:
                env[stmt.targets[0].id] = vals[0]
                if GQL_START.match(vals[0]):
                    docs.append(vals[0])
    if not docs:
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and GQL_START.match(node.value):
                docs.append(node.value)
    return docs


TOKEN = re.compile(r"\"[^\"]*\"|\.\.\.|[A-Za-z_][A-Za-z0-9_]*|[{}():@$!\[\]]|[^\s]")


def tokenize(doc: str) -> list[str]:
    doc = re.sub(r"#[^\n]*", "", doc)
    return TOKEN.findall(doc)


def named_type(t: str | None) -> str | None:
    if not t:
        return None
    return re.sub(r"[\[\]!\s]", "", t) or None


def check_cli_documents(docs: list[str], live: dict) -> dict:
    """Walk CLI GraphQL documents against the live docs.

    Reports root fields that are not published, and selected fields that the
    published parent type does not have. Roots that were never published are
    listed separately from ones the baseline had and the live docs removed.
    """
    fragments: dict[str, tuple[str, list[str]]] = {}
    operations: list[tuple[str, str, list[str]]] = []
    for doc in docs:
        toks = tokenize(doc)
        i = 0
        while i < len(toks):
            kind = toks[i]
            if kind == "fragment":
                fname = toks[i + 1]
                j = i + 2
                while j < len(toks) and toks[j] != "on":
                    j += 1
                on_type = toks[j + 1] if j + 1 < len(toks) else ""
                start = j + 2
                end = match_brace(toks, start)
                fragments[fname] = (on_type, toks[start:end])
                i = end
            elif kind in ("query", "mutation", "subscription"):
                j = i + 1
                while j < len(toks) and toks[j] != "{":
                    j += 1
                end = match_brace(toks, j)
                operations.append((kind, toks[i + 1] if i + 1 < len(toks) else "", toks[j:end]))
                i = end
            else:
                i += 1

    problems: list[dict] = []
    unpublished_roots: set[str] = set()
    checked_fields = 0

    def walk(tokens: list[str], parent: str | None, op_name: str, root_kind: str | None):
        nonlocal checked_fields
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok == "...":
                nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
                if nxt == "on":
                    on_type = tokens[i + 2]
                    start = i + 3
                    end = match_brace(tokens, start)
                    walk(tokens[start:end], on_type, op_name, None)
                    i = end
                    continue
                if nxt in fragments:
                    on_type, body = fragments[nxt]
                    walk(body, on_type, op_name, None)
                i += 2
                continue
            if tok in "{}":
                i += 1
                continue
            if re.match(r"[A-Za-z_]", tok):
                name = tok
                j = i + 1
                if j < len(tokens) and tokens[j] == ":":
                    name = tokens[j + 1]
                    j += 2
                # skip arguments and directives
                while j < len(tokens) and tokens[j] in ("(", "@"):
                    if tokens[j] == "@":
                        j += 1
                        if j < len(tokens):
                            j += 1
                        continue
                    depth = 0
                    while j < len(tokens):
                        if tokens[j] == "(":
                            depth += 1
                        elif tokens[j] == ")":
                            depth -= 1
                            if depth == 0:
                                j += 1
                                break
                        j += 1
                sub = None
                if j < len(tokens) and tokens[j] == "{":
                    end = match_brace(tokens, j)
                    sub = tokens[j:end]
                    j = end
                if root_kind:
                    roots = live["queries"] if root_kind == "query" else live["mutations"]
                    if name not in roots:
                        unpublished_roots.add(f"{root_kind} {name}")
                    ret = named_type((roots.get(name) or {}).get("returns"))
                    if sub is not None:
                        walk(sub, ret, op_name, None)
                else:
                    checked_fields += 1
                    tinfo = live["types"].get(parent or "")
                    if tinfo is not None and tinfo["fields"] and name not in tinfo["fields"] and name != "__typename":
                        problems.append({"operation": op_name, "type": parent, "field": name})
                    if sub is not None:
                        ftype = None
                        if tinfo is not None:
                            ftype = named_type((tinfo["fields"].get(name) or {}).get("type"))
                        walk(sub, ftype, op_name, None)
                i = j
                continue
            i += 1

    for kind, op_name, body in operations:
        root_kind = "mutation" if kind == "mutation" else "query"
        walk(body, None, op_name, root_kind)
    return {"documents": len(docs), "operations": len(operations), "fields_checked": checked_fields,
            "missing_fields": problems, "roots_not_published": sorted(unpublished_roots)}


def match_brace(tokens: list[str], start: int) -> int:
    """Index just past the '}' matching tokens[start] == '{'."""
    depth = 0
    i = start
    while i < len(tokens):
        if tokens[i] == "{":
            depth += 1
        elif tokens[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(tokens)


# ------------------------------------------------------------ output

def print_report(report: dict) -> None:
    live = report["live"]
    print(f"Crew docs version: {live['version'] or 'unknown'}; "
          f"{live['queries']} queries, {live['mutations']} mutations, {live['types']} types")
    d = report.get("diff")
    if d is None:
        print("No --baseline given; nothing to compare.")
    else:
        print(f"Compared with baseline {report['baseline'].get('version') or 'unknown'} "
              f"({report['baseline'].get('captured_at') or 'undated'})")
        labels = [
            ("queries_removed", "Queries removed"), ("queries_added", "Queries added"),
            ("mutations_removed", "Mutations removed"), ("mutations_added", "Mutations added"),
            ("types_removed", "Types removed"), ("types_added", "Types added"),
            ("fields_removed", "Fields removed"), ("fields_added", "Fields added"),
            ("newly_deprecated", "Newly deprecated"),
        ]
        if not d["has_drift"]:
            print("No drift.")
        for key, label in labels:
            if d[key]:
                print(f"\n{label}: {len(d[key])}")
                for item in d[key]:
                    print(f"  - {item}")
        if d.get("operations_changed"):
            print(f"\nOperation arguments or return types changed: {len(d['operations_changed'])}")
            for c in d["operations_changed"]:
                print(f"  - {c['operation']}: {c['from']} -> {c['to']}")
        if d["fields_changed"]:
            print(f"\nField types changed: {len(d['fields_changed'])}")
            for c in d["fields_changed"]:
                print(f"  - {c['field']}: {c['from']} -> {c['to']}")
    cli = report.get("cli")
    if cli:
        print(f"\nCLI documents checked: {cli['documents']} ({cli['operations']} operations, "
              f"{cli['fields_checked']} field selections)")
        removed_roots = set()
        if d:
            removed_roots = {f"query {n}" for n in d["queries_removed"]} | {f"mutation {n}" for n in d["mutations_removed"]}
        broken = [r for r in cli["roots_not_published"] if r in removed_roots]
        never = [r for r in cli["roots_not_published"] if r not in removed_roots]
        print(f"CLI roots removed from the docs: {len(broken)}")
        for r in broken:
            print(f"  - {r}")
        print(f"CLI roots not in the published docs (may be reverse-engineered): {len(never)}")
        for r in never:
            print(f"  - {r}")
        removed_fields = set(d["fields_removed"]) if d else set()
        print(f"CLI fields missing from their published type: {len(cli['missing_fields'])}")
        for p in cli["missing_fields"]:
            tag = " (removed since baseline)" if f"{p['type']}.{p['field']}" in removed_fields else ""
            print(f"  - {p['operation']}: {p['type']}.{p['field']}{tag}")
    if report.get("saved_snapshot"):
        print(f"\nSnapshot saved to {report['saved_snapshot']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check docs.trycrew.com for schema drift.")
    ap.add_argument("--url", default=DOCS_URL, help=f"Docs URL (default {DOCS_URL})")
    ap.add_argument("--live-file", help="Saved docs HTML, or a snapshot JSON, instead of fetching")
    ap.add_argument("--baseline", help="Baseline snapshot JSON to compare against")
    ap.add_argument("--save-snapshot", help="Write the current docs as a snapshot JSON")
    ap.add_argument("--queries-file", help="CLI GraphQL source to check, for example src/crewcli/queries.py")
    ap.add_argument("--json", action="store_true", help="Print the report as JSON")
    args = ap.parse_args(argv)

    try:
        if args.live_file:
            with open(args.live_file, encoding="utf-8") as f:
                raw = f.read()
            live = normalize_snapshot(json.loads(raw)) if raw.lstrip().startswith("{") else parse_docs(raw)
        else:
            live = parse_docs(fetch_docs(args.url))
        if not live["queries"] and not live["mutations"] and not live["types"]:
            print("ERROR: no operations or types found in the docs input", file=sys.stderr)
            return 2
        base = None
        if args.baseline:
            with open(args.baseline, encoding="utf-8") as f:
                base = normalize_snapshot(json.load(f))
    except (OSError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    report = {
        "live": {"version": live.get("version"), "captured_at": live.get("captured_at"),
                 "queries": len(live["queries"]), "mutations": len(live["mutations"]), "types": len(live["types"])},
    }
    drift = False
    if base is not None:
        d = diff_snapshots(base, live)
        report["baseline"] = {"version": base.get("version"), "captured_at": base.get("captured_at")}
        report["diff"] = d
        drift = d["has_drift"]
    if args.queries_file:
        try:
            docs = extract_documents(args.queries_file)
        except (OSError, SyntaxError) as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 2
        cli = check_cli_documents(docs, live)
        report["cli"] = cli
        removed_fields = set(report.get("diff", {}).get("fields_removed", []))
        removed_roots = set()
        if base is not None:
            removed_roots = {f"query {n}" for n in report["diff"]["queries_removed"]} | \
                            {f"mutation {n}" for n in report["diff"]["mutations_removed"]}
        if any(f"{p['type']}.{p['field']}" in removed_fields for p in cli["missing_fields"]) or \
                any(r in removed_roots for r in cli["roots_not_published"]):
            drift = True
    if args.save_snapshot:
        live_out = dict(live)
        live_out["format"] = SNAPSHOT_FORMAT
        with open(args.save_snapshot, "w", encoding="utf-8") as f:
            json.dump(live_out, f, indent=1, sort_keys=True)
        report["saved_snapshot"] = args.save_snapshot
    report["drift"] = drift
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)
    return 1 if drift else 0


if __name__ == "__main__":
    raise SystemExit(main())
