export const REPO = "https://github.com/emeffinsteve/crew-cli";
export const ISSUES = `${REPO}/issues/new?template=bug_report.yml`;
export const ISSUES_LIST = `${REPO}/issues`;
export const LICENSE_URL = `${REPO}/blob/main/LICENSE`;
export const ZIP_URL = `${REPO}/archive/refs/heads/main.zip`;
export const SNAPSHOT = "2026-12-05";
export const VERIFIED = "Dec 5, 2026";
export const GQL_URL = "https://api.trycrew.com/willow/graphql";
export const AUTH_URL = "https://api.trycrew.com/willow/auth";

export function url(path: string): string {
  const base = import.meta.env.BASE_URL || "/";
  const b = base.endsWith("/") ? base : `${base}/`;
  const clean = path.replace(/^\//, "");
  if (!clean) return b;
  const last = clean.split("/").pop() || "";
  const file = last.includes(".");
  const withSlash = file || clean.endsWith("/") ? clean : `${clean}/`;
  return b + withSlash;
}

export function editUrl(repoPath: string): string {
  return `${REPO}/blob/main/${repoPath}`;
}

export function stale(iso: string, now = Date.now()): boolean {
  const then = Date.parse(`${iso}T00:00:00Z`);
  if (Number.isNaN(then)) return false;
  return now - then > 90 * 24 * 60 * 60 * 1000;
}
