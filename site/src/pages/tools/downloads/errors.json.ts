import type { APIRoute } from "astro";
import { errorsJson } from "../../../lib/artifacts";
export const GET: APIRoute = () =>
  new Response(errorsJson(), { headers: { "Content-Type": "application/json; charset=utf-8" } });
