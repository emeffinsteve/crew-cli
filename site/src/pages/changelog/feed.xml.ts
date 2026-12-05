import type { APIRoute } from "astro";
import { getCollection } from "astro:content";

export const GET: APIRoute = async () => {
  const entries = (await getCollection("changelog")).sort((a, b) => a.data.order - b.data.order);
  const items = entries
    .map(
      (entry) => `  <entry>
    <title>${entry.data.title}</title>
    <updated>${entry.data.date}T12:00:00-05:00</updated>
    <id>https://emeffinsteve.github.io/crew-cli/changelog/#${entry.id}</id>
    <summary>${entry.data.summary}</summary>
  </entry>`,
    )
    .join("\n");
  const xml = `<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Crew API docs changelog (unofficial)</title>
  <id>https://emeffinsteve.github.io/crew-cli/changelog/feed.xml</id>
  <updated>2026-12-05T12:00:00-05:00</updated>
  <link href="https://emeffinsteve.github.io/crew-cli/changelog/"/>
${items}
</feed>
`;
  return new Response(xml, { headers: { "Content-Type": "application/atom+xml; charset=utf-8" } });
};
