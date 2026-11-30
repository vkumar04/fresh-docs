---
name: fresh-docs
description: "Use when you need authoritative, version-current documentation for a library, framework, runtime, or API — anything you'd previously reach for a docs-search MCP to answer. Covers npm, PyPI, and Hex (Elixir/HexDocs) packages plus mise-managed runtimes (node, elixir, erlang, python, …). Routes to llms.txt → GitHub Releases → CHANGELOG/MIGRATING at the installed-version tag → official docs page. Also audits dependency bumps (package.json, mix.lock, uv.lock, mise.toml) for breaking changes."
when_to_use: "Invoked as `/fresh-docs <library> [topic]`, or whenever you're about to recommend a library API and need to verify it isn't out of date, after `ncu -u` / `mise upgrade` / a lockfile bump, or when migrating across a major version."
argument-hint: "<library> [topic | migration | <api>]"
---

# /fresh-docs

Pull authoritative, version-current documentation for a library without relying on a single throttled source. Docs-search MCPs throttle (context7's monthly quota) or miss libraries (DevDocs has no TanStack Query, react-hook-form, or Vercel AI SDK). Modern libraries publish `llms.txt` — a curated file written for LLMs — which IS the canonical answer when it exists. After that, GitHub release notes and files at the installed version's tag are the closest thing to "what the maintainers think the docs are right now."

Everything below uses the `fresh-docs` CLI (on PATH via this plugin's `bin/`, or `~/.local/bin` for a manual install). It's stdlib Python launched by `uv`.

## When to use / not

Use it when you're about to recommend an API shape (`useQuery({ … })`, `streamText({ tools, stopWhen })`) and want to confirm it isn't deprecated; after a dependency or runtime bump; for migration guides; for "what's the current pattern for X in Y?".

Don't use it for provider-neutral programming questions, for questions about THIS codebase (read the code), for trivia where a wrong answer is cheap, or when you genuinely have current, confident knowledge — say so and move on.

## The strategy

Try sources in order of signal density; stop at the first that confidently answers. Always quote the source URL.

```
0. fresh-docs version <lib>           ← what's installed (pins everything below)
1. fresh-docs llms <lib> [--grep …]   ← llms.txt: AI-curated, current, terse
2. fresh-docs diff <lib> [from] [to]  ← GitHub release notes / CHANGELOG between versions
3. fresh-docs page <url>              ← a specific official docs page (browser UA, HTML stripped)
4. npm view <lib> readme              ← bare minimum, but version-pinned
```

### Step 0 — Installed version

```bash
fresh-docs version zod        # 4.3.6  node_modules/zod
fresh-docs version elixir     # 1.20.2 mise current
```

It checks mise (for runtimes), `node_modules`, `package-lock.json`, `bun.lock`, `pnpm-lock.yaml`, `yarn.lock`, `mix.lock`, `uv.lock`, `poetry.lock`, then `package.json`'s declared range. Not installed? Default to latest (`npm view <lib> version`, or what `fresh-docs diff <lib>` reports).

### Step 1 — llms.txt (never through WebFetch)

```bash
fresh-docs llms ai --grep "stopWhen"                     # ±2/+20 line windows around matches
fresh-docs llms uv --subpage "scripts"                   # index-format llms.txt: drill into a subpage
fresh-docs llms phoenix_live_view --subpage bindings --grep phx-click
```

**Do not WebFetch `llms.txt`.** WebFetch pre-summarizes with a small model that drops or invents detail on long files (it once claimed AI SDK v6's `Output.object` was deprecated — it isn't). The CLI fetches raw text, rejects 200-status HTML fallback pages (hexdocs.pm serves one for missing files), and auto-discovers unmapped libraries across npm → PyPI → hex.pm. Known libraries and their URLs: [reference/libraries.md](reference/libraries.md).

Responses are cached for 15 minutes, so repeated `--grep`s on a big file are instant. `--no-cache` forces a refetch.

### Step 2 — What changed between versions

```bash
fresh-docs diff zod                       # installed → latest
fresh-docs diff zod 4.5.0                 # installed → 4.5.0
fresh-docs diff ai 5.0.44 6.0.0 --json    # explicit range, structured output
fresh-docs diff erlang 28.5 29.1.2        # runtimes take mise version strings
fresh-docs audit --flag-breaking-only     # every bump since the last commit; exit 1 = breaking found
```

Release notes are the most accurate diff source. Breaking changes are extracted per project (`Breaking`, Changesets `Major Changes`, Erlang `POTENTIAL INCOMPATIBILITY`, Node `SEMVER-MAJOR`, …). Fallbacks, ecosystems, audit flags and exit codes: [reference/diff-and-audit.md](reference/diff-and-audit.md).

### Step 3 — A specific docs page

For libraries without llms.txt (react-hook-form, motion, tailwindcss, playwright — see the table), fetch the one page you need: `fresh-docs page https://react-hook-form.com/docs/useform`. Prefer this over WebFetch: it also gets past the 403s some sites return to WebFetch.

### Step 4 — npm README

`npm view <lib>@<version> readme | head -200` — version-pinned, low signal.

## Output format

When answering from a fetched source:

1. **State the source**: *"From llms.txt at ai-sdk.dev (fetched today):"* — never paraphrase without attribution.
2. **Quote the smallest snippet** that answers the question, not the page.
3. **Name the version** the docs are for, and whether it matches what's installed.
4. **Flag deprecations** when the user's code matches a pattern the docs mark deprecated.

When answering from training, say *"From training (no fetch)"* — don't imply you fetched anything. If the code is about to ship, verify instead.

## Common prompts

```
/fresh-docs <lib>                  # general "what's the current pattern" pass
/fresh-docs <lib> <api>            # one API — e.g. /fresh-docs ai streamText
/fresh-docs <lib> migration        # fresh-docs diff <lib> <installed-major-1> <installed>, then the migration guide
/fresh-docs deprecation-audit      # fresh-docs audit --flag-breaking-only
```

When something fails (403, 429, HTML instead of text, no sources at all, gh not logged in), see [reference/troubleshooting.md](reference/troubleshooting.md). If every source fails, say what you tried with URLs and that you couldn't verify — never invent.
