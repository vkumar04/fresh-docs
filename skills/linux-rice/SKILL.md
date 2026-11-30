---
name: linux-rice
description: "Use when configuring or troubleshooting a Linux desktop (\"ricing\"): Hyprland (window rules, binds, animations, hyprlock/hypridle/hyprpaper), Waybar, terminals (kitty, ghostty, foot), notifications (swaync, mako), launchers (rofi, fuzzel), on Arch Linux or NixOS with a configuration.nix. Gets config syntax from docs matching the INSTALLED version (Hyprland's syntax changes between releases), and audits what a `pacman -Syu` or `nixos-rebuild switch --upgrade` changed."
when_to_use: "Writing or fixing a hyprland.conf / Lua config, Waybar module, NixOS option, or dotfile; after a system upgrade broke the desktop; or when a guide's syntax doesn't match what the installed tool accepts."
argument-hint: "<tool> [topic]"
---

# /linux-rice

Desktop config syntax changes from release to release. Hyprland 0.57 added a Lua config (`hl.bind("keys", …)`), while 0.50's docs show `windowrule=RULE,PARAMETERS`. Blog posts, dotfile repos and your training data mix versions together. **Always get the syntax from docs matching the installed version, and say which version you used.** This skill uses the `fresh-docs` CLI from the same plugin.

## 1. Find out what's installed

```bash
fresh-docs version hyprland      # 0.57.2  pacman -Q   (or hyprctl version, mise, <tool> --version)
fresh-docs version waybar
```

On NixOS the version comes from the tool's own `--version` (`hyprctl version` for Hyprland), so Home Manager installs are covered too. If nothing is installed (planning on another machine), say so and use the newest docs.

## 2. Get the syntax for that version

| Need | Command |
|---|---|
| Hyprland config: binds, rules, animations, variables, dispatchers | `fresh-docs hypr <page-regex> [--grep …]` reads the wiki snapshot for the installed X.Y. `--list` shows every page |
| hyprlock / hypridle / hyprpaper | `fresh-docs hypr hyprlock` (pages under `hypr-ecosystem/user/`) |
| Waybar modules | `fresh-docs man waybar` and `fresh-docs man waybar-<module>` (clock, network, pulseaudio, hyprland-workspaces, …) |
| mako, swaync, rofi, wlogout, foot | `fresh-docs man <tool> --section 5` (config file format) |
| kitty / ghostty | `fresh-docs page https://sw.kovidgoyal.net/kitty/conf/`, `fresh-docs page https://ghostty.org/docs/config/reference` |
| Arch packaging, services, drivers, portals | `fresh-docs wiki arch <page or loose words> [--grep …]` (`--search` lists titles) |
| NixOS modules, `programs.hyprland`, options | `fresh-docs wiki nixos <page> [--grep …]` |

`fresh-docs hypr` picks the snapshot from the installed Hyprland version:
- **0.56.x** → the 0.56.0 snapshot.
- **Newer than every snapshot** → the latest-git wiki (the release is too new to have a snapshot yet).
- **Override** with `--version 0.55.0` or `--version git`.

Man pages and the Arch Wiki follow current Arch packages; on NixOS stable they may be a little ahead of your system.

**NixOS without flakes:** the config lives in `/etc/nixos/configuration.nix`, and packages come from the channel (`nixos-version` shows the release). Apply changes with `sudo nixos-rebuild switch` (add `--upgrade` to update the channel). Don't suggest flake-only syntax (`inputs.hyprland…`, `nix flake update`) unless the user is on flakes.

## 3. After an upgrade broke something

```bash
fresh-docs audit --pacman --fetch-diffs        # what the last pacman -Syu changed, with release notes
fresh-docs audit --pacman --since 2026-11-01   # everything since a date
fresh-docs audit --nixos --fetch-diffs         # previous vs current NixOS system generation
fresh-docs audit --nixos --flag-breaking-only  # only bumps with breaking changes; exit 1 if any
fresh-docs diff hyprland 0.56.1 0.57.2         # one tool's release notes between two versions
```

Only tools with a known release-notes repo get diffed: the Hyprland ecosystem, waybar, kitty, ghostty, swaync, mako, rofi, swww, wlogout and language runtimes. Everything else in the upgrade is counted. If a tool you care about isn't covered, `fresh-docs diff <owner>/<repo> <from> <to> --ecosystem github` works for any GitHub project.

Then check the config with the tool itself: `hyprctl configerrors` for Hyprland, or run the tool from a terminal to see its parse errors.

## Output

- Say the version the docs are for, e.g. *"From the Hyprland wiki 0.57.0 snapshot (installed 0.57.2):"*. Quote the smallest snippet that answers.
- When the user's config uses syntax from another version, say so. Show the version-correct form; don't silently mix the two.
- If docs for the installed version aren't available, say which version you used instead.
