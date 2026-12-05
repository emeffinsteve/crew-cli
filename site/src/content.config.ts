import { defineCollection, z } from "astro:content";
import { glob } from "astro/loaders";

const evidence = z.enum(["official", "tested", "captured", "inferred", "unknown"]);

const page = {
  title: z.string(),
  summary: z.string(),
  kicker: z.string(),
  evidence,
  money_moving: z.boolean().default(false),
  last_verified: z.string(),
  order: z.number().default(0),
  toc: z.array(z.object({ id: z.string(), label: z.string() })).default([]),
};

export const collections = {
  guides: defineCollection({
    loader: glob({ pattern: "**/*.mdx", base: "./src/content/guides" }),
    schema: z.object(page),
  }),
  concepts: defineCollection({
    loader: glob({ pattern: "**/*.mdx", base: "./src/content/concepts" }),
    schema: z.object(page),
  }),
  changelog: defineCollection({
    loader: glob({ pattern: "**/*.md", base: "./src/content/changelog" }),
    schema: z.object({
      title: z.string(),
      summary: z.string(),
      date: z.string(),
      date_label: z.string(),
      feed: z.enum(["docs", "drift"]),
      chip: z.string(),
      chip_variant: z.enum(["strong", "warning", "success", "info", "primary", "outline"]).default("strong"),
      evidence: evidence.optional(),
      order: z.number().default(0),
    }),
  }),
};
