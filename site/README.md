# Crew API docs (unofficial)

Static site for the portal at `https://emeffinsteve.github.io/crew-cli/`. It is not Crew's documentation.

## Edit content, not generated pages

- Guides: `src/content/guides/*.mdx`
- Concepts: `src/content/concepts/*.mdx`
- Changelog: `src/content/changelog/*.md`
- Operation descriptions: `src/content/operations.yaml`

Operation pages are generated from `docs/api-operations.md` plus that YAML file. Add a key whose name matches an operation in the index. A key that is not in the index fails the build. Do not invent fields. If a meaning is a guess, set `evidence: inferred` or `unknown`.

Examples stay fictional: Groceries, Electric Co, $123.45, `you@example.com`, `+15551234567`.

## Build

```bash
cd site
npm ci
npm run build
```

The build emits the site, a Pagefind index, Markdown twins, and fails on a broken internal link. `npm run preview` serves `dist` with the `/crew-cli/` base path.

## Fonts

Family (Regular, Medium, Bold) is the display face from the design-system export. Inter and JetBrains Mono are latin subsets under the SIL Open Font License. License texts are next to the files in `src/fonts/`.
