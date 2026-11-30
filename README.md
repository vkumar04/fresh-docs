# fresh-docs

A Claude Code plugin (two skills + a single-file Python CLI) for pulling **authoritative, version-current documentation** without depending on any single docs source: libraries and runtimes (`fresh-docs` skill), and Linux desktop configuration on Arch / NixOS with Hyprland (`linux-rice` skill).

## Why

The default docs-search tools each have failure modes:

- **context7** has a monthly quota that runs out mid-session.
- **DevDocs.io** (and `dsearch` on top of it) misses many modern libraries — no TanStack Query, no react-hook-form, no Vercel AI SDK, no Motion.
- **WebFetch** runs a small fast model to pre-summarize, which on long `llms.txt` files drops critical detail (it told us `Output.object` was deprecated in Vercel AI SDK v6 — it wasn't).
- **WebFetch** also fails on `403 Forbidden` from sites that filter its user agent (react-hook-form.com).
- **Hand-written `jq` filters** on GitHub release tags do lexicographic comparison, which is broken for semver (`"v11.14.0"` is lex-less than `"v11.5.0"`).

Most modern libraries publish `llms.txt` — a single curated text file specifically designed for LLM consumption. When it exists, it's the gold path. `fresh-docs` routes there first, then falls back to GitHub Releases (with proper semver), CHANGELOG/MIGRATING at the version tag, an official docs page (with a real UA), or the npm README.

Works across **npm, PyPI, Hex**, **mise-managed runtimes** (node, elixir, erlang, python, bun, deno, go, rust, uv, ruff, gh), and **Linux desktop tools** (Hyprland and its ecosystem, waybar, kitty, ghostty, swaync, mako, rofi, swww, wlogout).

## Install

**Prerequisite**: `uv` on PATH — any install works: `mise use -g uv`, `brew install uv`, or `curl -LsSf https://astral.sh/uv/install.sh | sh`. With mise, make sure non-interactive shells (Claude Code's Bash tool) see it too: `eval "$(mise activate zsh --shims)"` for non-interactive shells, or put `~/.local/share/mise/shims` on PATH. On NixOS, set `UV_PYTHON_DOWNLOADS=never` or enable `programs.nix-ld`.

### As a Claude Code plugin (recommended)

```
/plugin install fresh-docs --marketplace vkumar04/fresh-docs
```

or in two steps (older Claude Code): `/plugin marketplace add vkumar04/fresh-docs`, then `/plugin install fresh-docs@fresh-docs`. The plugin puts the `fresh-docs` CLI on Claude's PATH and installs the skill; `/plugin update` keeps both current.

### Manually

```bash
git clone https://github.com/vkumar04/fresh-docs && cd fresh-docs
mise run install        # or by hand:
#   install -m 755 bin/fresh-docs ~/.local/bin/fresh-docs
#   cp -R skills/fresh-docs skills/linux-rice ~/.claude/skills/
```

Just the CLI: `curl -fsSL https://raw.githubusercontent.com/vkumar04/fresh-docs/main/bin/fresh-docs -o ~/.local/bin/fresh-docs && chmod +x ~/.local/bin/fresh-docs`. (It moved from the repo root to `bin/` in 1.0.)

Verify: `fresh-docs llms ai --grep "stopWhen"`. Then `/fresh-docs <library> <topic>` works in Claude Code.

## CLI

```bash
# What's installed here? mise, node_modules, package-lock/bun/pnpm/yarn locks, mix.lock, uv.lock, poetry.lock
fresh-docs version <library>

# Raw llms.txt — no LLM pre-summary, optional grep extraction / index drill-in
fresh-docs llms <library> [--grep <regex>] [--subpage <regex>]

# Any docs page — browser UA, HTML strip + entity decode
fresh-docs page <url>

# Release notes between two versions (breaking-change-aware). Omit versions to
# go installed → latest, or give one to go installed → it.
# No releases? Falls back to CHANGELOG.md sliced to the range, then commit subjects.
fresh-docs diff <library> [from] [to] [--json] [--ecosystem npm|pypi|hex|runtime|github]

# Every dependency bump since a commit, across package.json, mix.lock, uv.lock,
# mise.toml and .tool-versions
fresh-docs audit [--since <ref>] [--include-patch] [--packages a,b] [--manifest m] [--all-deps] [--fetch-diffs] [--json]
fresh-docs audit --flag-breaking-only   # exit 1 if any bump has a breaking block → CI gate
                                        # exit 2 if none did but some deps couldn't be checked

# Linux desktop
fresh-docs hypr <page> [--grep …] [--version X|git] [--list]  # Hyprland wiki snapshot matching installed Hyprland
fresh-docs wiki arch|nixos <page or words> [--grep …] [--search]  # raw Arch / NixOS wiki pages
fresh-docs man <page> [--section N] [--grep …]              # man pages from man.archlinux.org
fresh-docs audit --pacman [--since <date>]                  # what the last pacman -Syu changed
fresh-docs audit --nixos [--since <generation>]             # previous vs current NixOS generation

fresh-docs map [--markdown]             # the built-in library → docs map
fresh-docs check-map                    # live-verify every llms.txt URL (exit 2 on dead entries)
fresh-docs cache path|clear             # the 15-minute response cache
```

Every subcommand takes `--no-cache`. Environment: `FRESH_DOCS_TIMEOUT` (seconds, default 60), `FRESH_DOCS_CACHE_TTL` (seconds, default 900, `0` = off), `GH_TOKEN` / `GITHUB_TOKEN`.

Examples:

```bash
fresh-docs version zod                                        # 4.3.6  node_modules/zod
fresh-docs diff zod                                           # installed → latest
fresh-docs llms ai --grep "stopWhen"                          # AI SDK stop predicate
fresh-docs llms uv --subpage "scripts"                        # uv PEP 723 inline metadata
fresh-docs llms phoenix_live_view --subpage "bindings" --grep "phx-click"   # Elixir/HexDocs
fresh-docs page "https://react-hook-form.com/docs/useform"    # site that 403s WebFetch
fresh-docs diff @testcontainers/postgresql 11.14.0 12.0.0     # v11→v12 breaking changes
fresh-docs diff ecto 3.12.0 3.13.0 --ecosystem hex            # Elixir; name also exists on npm
fresh-docs diff elixir 1.20.2-otp-28 1.20.5-otp-29            # after `mise upgrade` — mise version strings OK
fresh-docs diff hyprwm/Hyprland 0.56.0 0.57.2 --ecosystem github   # any GitHub repo
fresh-docs audit --flag-breaking-only                          # post-`ncu -u` CI gate
fresh-docs hypr binds                                          # Hyprland binds for the installed version
fresh-docs hypr window-rules --version 0.50.0                  # an older snapshot's syntax
fresh-docs wiki arch Hyprland --grep portal                    # Arch Wiki, raw wikitext
fresh-docs wiki nixos hyprland --grep programs.hyprland        # NixOS Wiki
fresh-docs man waybar-clock --grep format-alt                  # Waybar module options
fresh-docs audit --nixos --fetch-diffs                         # after nixos-rebuild switch --upgrade
```

## Linux ricing (`linux-rice` skill)

Desktop config syntax changes between releases: Hyprland 0.57 moved to a Lua config, while 0.50's wiki documents `windowrule=RULE,PARAMETERS`. The `linux-rice` skill finds the installed version (`pacman -Q`, `hyprctl version`, or the tool's `--version`, which also covers NixOS / Home Manager), then reads the docs for that version:

- **Hyprland**: `wiki.hypr.land` publishes a frozen snapshot per minor release. `fresh-docs hypr` picks X.Y.0 for an installed X.Y.z, and uses latest git when the release is newer than every snapshot.
- **Arch Wiki / NixOS Wiki**: raw wikitext via MediaWiki `?action=raw`, found by title, title prefix or full-text search; redirects are followed.
- **Man pages** (`man.archlinux.org`, plain text): Waybar modules, mako, swaync, rofi and others document their config only here.
- **Upgrade audits**: `audit --pacman` reads `/var/log/pacman.log`; `audit --nixos` diffs system generations with `nix store diff-closures`. It works with a plain `configuration.nix`; no flakes needed.

**GitHub access**: `gh api` when gh is logged in; otherwise plain HTTPS to api.github.com, using `GH_TOKEN`/`GITHUB_TOKEN` if set, else unauthenticated (60 requests/hr — enough for a few diffs; release paging stops as soon as it's past the range to stay inside it).

## How the skill routes

```
0. fresh-docs version <lib>           ← what's installed (pins everything below)
1. fresh-docs llms <lib>              ← llms.txt: AI-curated, current, terse
2. fresh-docs diff <lib> [from] [to]  ← release notes / CHANGELOG / commits between versions
3. fresh-docs page <url>              ← a specific official docs page
4. npm view <lib> readme              ← bare minimum, but version-pinned
```

`skills/linux-rice/SKILL.md` routes desktop-config questions to `hypr` / `wiki` / `man` / `audit --pacman|--nixos`. `skills/fresh-docs/SKILL.md` holds the library routing; detail lives in `reference/` and loads only when needed: the library table ([libraries.md](skills/fresh-docs/reference/libraries.md)), diff/audit internals ([diff-and-audit.md](skills/fresh-docs/reference/diff-and-audit.md)), and failure handling ([troubleshooting.md](skills/fresh-docs/reference/troubleshooting.md)).

## Extending the library map

`LIBRARIES` in `bin/fresh-docs` is the single source of truth. After editing it:

```bash
mise run gen-docs     # regenerate skills/fresh-docs/reference/libraries.md (a test fails if you forget)
mise run check-map    # live-verify every llms.txt URL
```

`check-map` flags `DEAD` for non-200s and for 200-status `text/html` responses — hexdocs.pm serves an HTML fallback page for missing files, so a bare status check lies. Per-project breaking-change wording lives in `BREAKING_HINTS`.

## Development

```bash
mise install
mise run ci          # ruff + tests on Python 3.10 (minimum) and 3.14
mise run validate    # claude plugin validate
mise run install     # manual install from this checkout
```

Or without mise: `python3 test_fresh_docs.py`. Stdlib-only `unittest`, no network: semver/tag parsing (Changesets `@scope/pkg@1.2.3`, §11 pre-release ordering, runtime tag styles), GitHub URL parsing, repo resolution, the diff fallback chain with the GitHub API faked, release-list paging and the gh → HTTPS fallback, the response cache, per-project breaking extraction, lockfile version detection, multi-manifest audit, the `--flag-breaking-only` exit-code contract, and generated-docs drift.

CI runs `mise run ci` on Linux and macOS for every push; a weekly job runs `check-map` and opens an issue when a URL dies.

## License

MIT.
