# `fresh-docs diff` and `fresh-docs audit`

## diff

```bash
fresh-docs diff <lib>                  # installed → latest
fresh-docs diff <lib> <to>             # installed → <to>
fresh-docs diff <lib> <from> <to>      # explicit range, (from, to]
  --json                               # releases[].breaking_blocks etc.
  --ecosystem auto|npm|pypi|hex|runtime|github
```

**Resolving the repo.**
- Runtimes and tools as mise names them (`node`, `elixir`, `erlang`, `python`, `bun`, `deno`, `go`, `rust`, `uv`, `ruff`, `gh`) go to their own repos **before** npm is consulted. npm has unrelated packages with those names (`node` → aredridel/node-bin-gen).
- Everything else goes npm → PyPI → hex.pm. The npm lookup uses the **to-version's** metadata, because packages move repos (`prisma@7.10.1` lives in prisma/orm). If npm knows the name, auto mode never falls through to the other registries; falling through is how name collisions resolve to the wrong repo.
- When the version came from a lockfile, that lockfile picks the registry: `mix.lock` → Hex.
- `--ecosystem github` takes an `owner/repo` as the library.

**Versions.** Tags parse as semver: `v1.2.3`, `1.2.3`, `pkg@1.2.3`, `@scope/pkg@1.2.3`, and runtime styles `OTP-28.5`, `bun-v1.3.2`, `go1.25.4`. mise strings are normalized: `1.20.2-otp-28` → `1.20.2`, erlang `28.5` → `28.5.0`. Pre-releases are skipped unless `from` or `to` is one. Four-part erlang patch tags (`OTP-27.3.4.2`) aren't semver and are skipped.

**Where the notes come from, in order:**
1. **Direct lookup** of each published npm version's release (ranges of ≤25 versions). This is fast on repos that ship daily canaries.
2. **Release listing**, 100 per page, newest first. Paging stops once a page is entirely older than `from`. It's capped at 50 pages with a GitHub login and 5 without; when the cap is hit, a tags-API backfill finds older tags.
3. **CHANGELOG.md** at the to-version tag (the package `directory` first, then the repo root), sliced to the `(from, to]` headings. Then CHANGELOG.md on the default branch, accepted only if it has a heading in range. radix-ui publishes no releases or tags.
4. **Commit subjects** between the two tags. Conventional-commit `!:` and `BREAKING` count as breaking. prisma/orm tags releases but writes no notes.
5. `@types/*` short-circuits: DefinitelyTyped publishes no release notes.

**Breaking-change extraction.**
- Generic rules: `## Breaking` / `### 🚨 Breaking` / Changesets `### Major Changes` headings.
- Per-project rules (`BREAKING_HINTS` in the CLI): Erlang `*** POTENTIAL INCOMPATIBILITY ***` entries, Elixir `Hard deprecations` sections, Node `Deprecations and Removals` plus `(SEMVER-MAJOR)` lines.
- An empty `breaking_blocks` means no match, not proof of safety. Skim the bodies for majors.

**GitHub access.** Uses `gh api` when gh is logged in (5000 requests/hr). Otherwise it calls api.github.com directly with `$GH_TOKEN`/`$GITHUB_TOKEN`, or unauthenticated (60/hr: a few diffs, not a big audit). Rate-limit errors say how to fix it.

## audit

Reports dependency changes since a git ref, across every manifest present:

| Manifest | Registry | Notes |
|---|---|---|
| `package.json` | npm | deps + devDeps; `^`/`~` stripped |
| `mix.lock` | Hex | only deps named in `mix.exs` (direct) unless `--all-deps` |
| `uv.lock` | PyPI | only deps named in `pyproject.toml` unless `--all-deps` |
| `mise.toml`, `.tool-versions` | mise | runtimes → their repos; `npm:`/`pipx:` → npm/PyPI; `github:`/`ubi:`/`aqua:owner/repo` → that repo |

```bash
fresh-docs audit                       # bump report; per manifest: dirty → vs its last commit,
                                       # clean → vs the commit before its last change
fresh-docs audit --fetch-diffs         # + release notes per dep (8 in parallel)
fresh-docs audit --flag-breaking-only  # only bumps with breaking blocks → CI gate
fresh-docs audit --since v1.2.0 --json # any git ref; structured output
fresh-docs audit --manifest mise.toml  # just one manifest
```

### System upgrades (Arch, NixOS)

```bash
fresh-docs audit --pacman [--since 2026-11-01]   # last pacman -Syu from /var/log/pacman.log, or since a date
fresh-docs audit --nixos [--since <generation>]  # previous vs current NixOS system generation
```

- `--pacman` reads `upgraded`/`downgraded` lines and strips epoch, pkgrel and `-git` suffixes (`1:0.57.2.r12.gabc-1` → `0.57.2`). The default window is the last transaction that upgraded anything. Set `FRESH_DOCS_PACMAN_LOG` to read a different log.
- `--nixos` runs `nix store diff-closures` between `/nix/var/nix/profiles/system-<N>-link` generations. That's exactly what the last `nixos-rebuild switch [--upgrade]` changed. It works with channel-based `configuration.nix`; no flake needed. nixpkgs attribute names map to tools (`swaynotificationcenter` → `swaync`).
- Only tools with a known repo (the runtime/tool list: runtimes, Hyprland ecosystem, waybar, kitty, ghostty, swaync, mako, rofi, swww, wlogout) get diffed. Other upgraded packages are counted under `other_upgrades`, not reported as unchecked.

**Exit codes with `--flag-breaking-only`:** `1` if any bump has a breaking block, `2` if none did but some deps couldn't be checked, `0` if all clear. Deps whose notes couldn't be fetched, and mise tools with no known source (`cargo:`, plain `jq`), are listed under **Couldn't check**; they never count as clear. Non-exact versions (`lts`, `26`, `latest`) are listed but not diffed.
