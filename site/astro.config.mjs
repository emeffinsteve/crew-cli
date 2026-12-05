import { defineConfig } from "astro/config";
import mdx from "@astrojs/mdx";
import sitemap from "@astrojs/sitemap";
import { mdTwins } from "./integrations/md-twins.mjs";

export default defineConfig({
  site: "https://emeffinsteve.github.io",
  base: "/crew-cli",
  trailingSlash: "always",
  integrations: [mdx(), sitemap(), mdTwins()],
});
