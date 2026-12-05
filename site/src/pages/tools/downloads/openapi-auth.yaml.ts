import type { APIRoute } from "astro";
import { openApi } from "../../../lib/artifacts";
export const GET: APIRoute = () =>
  new Response(openApi(), { headers: { "Content-Type": "application/yaml; charset=utf-8" } });
