#!/usr/bin/env python3
"""Render an email receipt (HTML or plain text) to a clean PDF via headless Chrome."""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import tempfile

CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")


def find_chrome(override: str | None = None) -> str:
    if override:
        return os.path.expanduser(override)
    env = os.environ.get("CHROME_BIN")
    if env:
        return env
    for name in CHROME_CANDIDATES:
        found = shutil.which(name)
        if found:
            return found
    return CHROME_CANDIDATES[0]


ACTIVE_TAGS = ("script", "iframe", "frame", "frameset", "object", "embed", "applet", "noscript", "template")


def sanitize_email_html(h: str) -> str:
    """Remove scripts, embedded frames/objects, meta refresh, base tags, and inline event handlers."""
    for tag in ACTIVE_TAGS:
        h = re.sub(rf"<{tag}\b[^>]*>.*?</{tag}\s*>", " ", h, flags=re.DOTALL | re.IGNORECASE)
        h = re.sub(rf"</?{tag}\b[^>]*>", " ", h, flags=re.IGNORECASE)
    h = re.sub(r"<(meta|base|link)\b[^>]*>", " ", h, flags=re.IGNORECASE)
    h = re.sub(r"</?form\b[^>]*>", " ", h, flags=re.IGNORECASE)
    h = re.sub(r"\son[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", " ", h, flags=re.IGNORECASE)
    h = re.sub(r"(href|src|action)\s*=\s*(\"\s*javascript:[^\"]*\"|'\s*javascript:[^']*')", " ", h, flags=re.IGNORECASE)
    return h


def strip_tags(h: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", h))


def build_html(meta: dict) -> str:
    subj = html.escape(meta.get("subject") or "Email Receipt")
    frm = html.escape(meta.get("from") or "")
    to = html.escape(meta.get("to") or "")
    dt = html.escape(meta.get("date") or "")
    tid = html.escape(meta.get("thread_id") or "")
    body_html = meta.get("body_html") or ""
    body_text = meta.get("body_text") or ""

    if body_html.strip():
        content = sanitize_email_html(body_html)
        # Matching reads both bodies, so keep the plain-text body too when it adds content.
        if body_text.strip() and body_text.strip() not in strip_tags(sanitize_email_html(body_html)):
            content += "<hr><pre style='white-space:pre-wrap'>" + html.escape(body_text) + "</pre>"
    else:
        content = ("<pre style='white-space:pre-wrap;font-family:system-ui,-apple-system,sans-serif;"
                   "font-size:13px;line-height:1.45;'>" + html.escape(body_text) + "</pre>")

    # Email HTML is untrusted: remove active or navigating elements before rendering.
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:;">
<title>{subj}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 20px; color: #111; }}
  .email-header {{ border-bottom: 1px solid #d0d7de; padding-bottom: 10px; margin-bottom: 16px; font-size: 12px; color: #444; }}
  .email-header h1 {{ font-size: 16px; margin: 0 0 6px 0; color: #111; }}
  .email-header div {{ margin: 2px 0; }}
  img {{ max-width: 100%; height: auto; }}
  table {{ max-width: 100%; }}
</style>
</head>
<body>
  <div class="email-header">
    <h1>{subj}</h1>
    <div><strong>From:</strong> {frm}</div>
    <div><strong>To:</strong> {to}</div>
    <div><strong>Date:</strong> {dt}</div>
    <div><strong>Thread ID:</strong> {tid}</div>
  </div>
  <div class="email-body">{content}</div>
</body>
</html>"""


def render_to_pdf(meta: dict, out_pdf: str, chrome_bin: str | None = None) -> int:
    out_pdf = os.path.abspath(out_pdf)
    out_dir = os.path.dirname(out_pdf)
    os.makedirs(out_dir, exist_ok=True)
    doc = build_html(meta)
    fd, tmp_pdf = tempfile.mkstemp(suffix='.pdf', dir=out_dir)
    os.close(fd)
    os.unlink(tmp_pdf)  # Chrome must create it; a stale file cannot pass the check.
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tf:
        tf.write(doc)
        html_path = tf.name
    try:
        subprocess.run(
            [
                find_chrome(chrome_bin),
                "--headless=new",
                "--disable-gpu",
                "--disable-javascript",
                "--host-resolver-rules=MAP * ~NOTFOUND",
                "--disable-dev-shm-usage",
                "--virtual-time-budget=3000",
                "--no-pdf-header-footer",
                f"--print-to-pdf={tmp_pdf}",
                "file://" + html_path,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    finally:
        try:
            os.unlink(html_path)
        except OSError:
            pass
    if not os.path.isfile(tmp_pdf) or os.path.getsize(tmp_pdf) <= 0:
        if os.path.exists(tmp_pdf):
            os.unlink(tmp_pdf)
        raise RuntimeError("Chrome did not produce a PDF")
    os.replace(tmp_pdf, out_pdf)
    return os.path.getsize(out_pdf)


def main() -> int:
    ap = argparse.ArgumentParser(description="Render a JSON email receipt to PDF.")
    ap.add_argument("input_json", help="Path to email JSON file (subject, from, to, date, body_html or body_text)")
    ap.add_argument("output_pdf", help="Path to output PDF file")
    ap.add_argument("--chrome-bin", default=None, help="Chrome/Chromium binary (default: $CHROME_BIN or found on PATH)")
    args = ap.parse_args()
    with open(args.input_json, encoding="utf-8") as f:
        meta = json.load(f)
    size = render_to_pdf(meta, args.output_pdf, args.chrome_bin)
    print(f"Rendered {args.output_pdf} ({size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
