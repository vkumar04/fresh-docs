# When a source fails

- **WebFetch returns 403.** Many docs sites block WebFetch's user agent (react-hook-form.com does). Retry with `fresh-docs page <url>`, which uses a browser UA and strips the HTML. That works for most WebFetch 403s. Move on to the next source only if it also fails.
- **A 200 response that's actually HTML.** hexdocs.pm and some CDNs serve an HTML fallback page with status 200 for files that don't exist. The CLI rejects these. If you're fetching by hand, check the first bytes for `<!DOCTYPE`/`<html` before trusting the response.
- **429.** Back off and try the next source. Don't retry the same URL.
- **GitHub rate limit, or `gh` not logged in.** The CLI falls back to unauthenticated HTTPS (60 requests/hr). For more, have the user run `gh auth login` or set `GH_TOKEN`.
- **Slow `llms.txt`.** Some sites build the file on request (ai-sdk.dev takes ~20s before sending anything). The default timeout is 60s; change it with `FRESH_DOCS_TIMEOUT=<seconds>`. Repeat fetches within 15 minutes come from the cache.
- **Stale result.** Pass `--no-cache` or run `fresh-docs cache clear`.
- **Library on a custom domain.** Get the homepage with `npm view <lib> homepage`, or find the "Documentation" link in the README.
- **Summarizer disagreement.** If a WebFetch summary doesn't match the code you're looking at, fetch a more specific URL (`/docs/reference/<api>` rather than the top-level page). Summaries of long pages lose nuance.
- **Every source fails.** Report what you tried, with URLs, and say clearly that you couldn't verify. "I couldn't find authoritative docs; my training says X" beats inventing.

## Without the CLI

```bash
# llms.txt: a browser-like UA avoids 403s on the default curl UA
curl -fsSL --max-time 60 -A "Mozilla/5.0 (compatible; fresh-docs/1.0)" "https://ai-sdk.dev/llms.txt" \
  | grep -B2 -A20 "<topic>"

# Release notes for one tag
gh api "repos/<owner>/<repo>/releases/tags/v<version>" --jq .body

# CHANGELOG / migration guide at the tag (monorepos: try packages/<pkg>/CHANGELOG.md too)
curl -fs "https://raw.githubusercontent.com/<owner>/<repo>/v<version>/CHANGELOG.md" | head -200
curl -fs "https://raw.githubusercontent.com/<owner>/<repo>/v<version>/MIGRATING.md" | head -200

# Elixir package metadata
curl -s "https://hex.pm/api/packages/<lib>" | jq -r '.latest_stable_version, .docs_html_url'
```

Don't use jq to compare release tags against each other. jq compares strings, so `"v11.14.0"` sorts before `"v11.5.0"`. The CLI compares them as semver.
