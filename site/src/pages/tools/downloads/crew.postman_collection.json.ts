import type { APIRoute } from "astro";
import { postmanCollection } from "../../../lib/artifacts";
export const GET: APIRoute = () =>
  new Response(postmanCollection(), { headers: { "Content-Type": "application/json; charset=utf-8" } });
