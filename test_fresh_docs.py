#!/usr/bin/env python3
"""Unit tests for the fresh-docs CLI. Stdlib only:

    python3 test_fresh_docs.py

The CLI file has no .py extension, so load it as a module by path.
"""

import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import typing
import unittest

os.environ["FRESH_DOCS_CACHE_TTL"] = "0"  # tests never read or write the real cache

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin", "fresh-docs")
_loader = importlib.machinery.SourceFileLoader("fresh_docs", _PATH)
_spec = importlib.util.spec_from_loader("fresh_docs", _loader)
fd = importlib.util.module_from_spec(_spec)
_loader.exec_module(fd)


class ParseSemverTests(unittest.TestCase):
    def test_plain_and_v_prefixed(self):
        self.assertEqual(fd.parse_semver("v6.0.191")[:3], (6, 0, 191))
        self.assertEqual(fd.parse_semver("6.0.191")[:3], (6, 0, 191))

    def test_changesets_monorepo_tag(self):
        self.assertEqual(fd.parse_semver("ai@6.0.191")[:3], (6, 0, 191))

    def test_scoped_monorepo_tag(self):
        # Regression: `(?:[^@\s]+@)?` couldn't match the leading `@` of a
        # scope, so every @scope/pkg@x.y.z tag was silently dropped.
        self.assertEqual(
            fd.parse_semver("@ai-sdk/anthropic@3.0.79")[:3], (3, 0, 79)
        )

    def test_semver_ordering_not_lexicographic(self):
        self.assertGreater(fd.parse_semver("11.14.0"), fd.parse_semver("11.5.0"))

    def test_prerelease_sorts_before_release(self):
        self.assertLess(fd.parse_semver("1.2.3-beta.2"), fd.parse_semver("1.2.3"))

    def test_build_metadata_ignored_for_precedence(self):
        self.assertEqual(fd.parse_semver("1.2.3+sha.abc"), fd.parse_semver("1.2.3"))

    def test_garbage_returns_none(self):
        for bad in ("", "not-a-version", "1.2", "v1", "pkg@1.2"):
            self.assertIsNone(fd.parse_semver(bad), repr(bad))


class TagMatchesLibraryTests(unittest.TestCase):
    def test_single_package_tags_always_match(self):
        self.assertTrue(fd.tag_matches_library("v6.0.191", "ai"))
        self.assertTrue(fd.tag_matches_library("6.0.191", "anything"))

    def test_monorepo_tag_matches_its_package_only(self):
        self.assertTrue(fd.tag_matches_library("ai@6.0.191", "ai"))
        self.assertFalse(fd.tag_matches_library("ai@6.0.191", "zod"))

    def test_scoped_monorepo_tag(self):
        self.assertTrue(
            fd.tag_matches_library("@ai-sdk/anthropic@3.0.79", "@ai-sdk/anthropic")
        )
        self.assertFalse(
            fd.tag_matches_library("@ai-sdk/anthropic@3.0.79", "@ai-sdk/react")
        )


class BumpTypeTests(unittest.TestCase):
    def test_bump_classification(self):
        self.assertEqual(fd._bump_type("1.2.3", "2.0.0"), "major")
        self.assertEqual(fd._bump_type("^1.2.3", "^1.3.0"), "minor")
        self.assertEqual(fd._bump_type("~1.2.3", "~1.2.4"), "patch")
        self.assertEqual(fd._bump_type("junk", "1.2.3"), "unknown")


class StripSemverPrefixTests(unittest.TestCase):
    def test_prefixes(self):
        for raw, want in (
            ("^1.2.3", "1.2.3"),
            ("~1.2.3", "1.2.3"),
            (">=1.2.3", "1.2.3"),
            ("1.2.3", "1.2.3"),
        ):
            self.assertEqual(fd._strip_semver_prefix(raw), want)


class BreakingBlockTests(unittest.TestCase):
    def _blocks(self, body):
        return [m.group(0) for m in fd._BREAKING_BLOCK_RE.finditer(body)]

    def test_breaking_heading(self):
        body = "## Breaking Changes\n- removed foo\n\n## Fixes\n- bar\n"
        blocks = self._blocks(body)
        self.assertEqual(len(blocks), 1)
        self.assertIn("removed foo", blocks[0])
        self.assertNotIn("bar", blocks[0])

    def test_emoji_decorated_heading(self):
        self.assertEqual(len(self._blocks("### 🚨 Breaking\n- gone\n")), 1)

    def test_changesets_major_changes_heading(self):
        # Changesets repos (vercel/ai, TanStack) never write a "Breaking"
        # heading — their breaking changes land under "### Major Changes".
        body = "### Major Changes\n- dee8b05: ai SDK 6\n\n### Patch Changes\n- fix\n"
        blocks = self._blocks(body)
        self.assertEqual(len(blocks), 1)
        self.assertIn("ai SDK 6", blocks[0])
        self.assertNotIn("Patch Changes", blocks[0])

    def test_minor_and_patch_changes_do_not_match(self):
        self.assertEqual(
            self._blocks("### Minor Changes\n- x\n\n### Patch Changes\n- y\n"), []
        )


class LooksLikeHtmlTests(unittest.TestCase):
    def test_html_fallback_pages_detected(self):
        # hexdocs.pm serves an HTML fallback page with status 200 for
        # missing llms.txt files — status checks alone lie.
        self.assertTrue(fd._looks_like_html("<!DOCTYPE html>\n<html>…"))
        self.assertTrue(fd._looks_like_html("  \n<html lang='en'>"))

    def test_markdown_passes(self):
        self.assertFalse(fd._looks_like_html("# Ecto v3.14.0 - Table of Contents"))
        self.assertFalse(fd._looks_like_html("Plain llms.txt prose with <code> later"))


class ReadPackageJsonTests(unittest.TestCase):
    def test_reads_plain_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"dependencies": {"zod": "^4.0.0"}}, f)
        try:
            pkg = fd._read_package_json(f.name)
            self.assertEqual(pkg["dependencies"]["zod"], "^4.0.0")
        finally:
            os.unlink(f.name)

    def test_unknown_ref_returns_none(self):
        self.assertIsNone(fd._read_package_json("no-such-ref-xyz"))


class ParseGithubUrlTests(unittest.TestCase):
    def test_dotted_repo_names(self):
        # Regression: `[^/.]+` rejected vercel/next.js, so `next` fell
        # through to PyPI and resolved to an unrelated repo.
        self.assertEqual(fd.parse_github_url("git+https://github.com/vercel/next.js.git"), "vercel/next.js")
        self.assertEqual(fd.parse_github_url("https://github.com/socketio/socket.io"), "socketio/socket.io")

    def test_url_forms(self):
        for url, want in (
            ("git+https://github.com/radix-ui/primitives.git", "radix-ui/primitives"),
            ("git+ssh://git@github.com/a/b.git", "a/b"),
            ("git@github.com:a/b.git", "a/b"),
            ("https://github.com/a/b/tree/main/packages/x", "a/b"),
            ("https://github.com/a/b#readme", "a/b"),
            ("github:a/b", "a/b"),
            ("a/b", "a/b"),
        ):
            self.assertEqual(fd.parse_github_url(url), want, url)

    def test_non_github_returns_none(self):
        for url in ("", "https://gitlab.com/a/b", "https://example.com", "https://github.com/a"):
            self.assertIsNone(fd.parse_github_url(url), url)


class ResolveGithubRepoTests(unittest.TestCase):
    def setUp(self):
        self._real = (fd.npm_view, fd._pypi_urls, fd._hex_urls)
        self.pypi_called = False

        def fake_pypi(_):
            self.pypi_called = True
            return ["https://github.com/someone/unrelated"]

        fd._pypi_urls = fake_pypi
        fd._hex_urls = lambda _: []

    def tearDown(self):
        fd.npm_view, fd._pypi_urls, fd._hex_urls = self._real

    def test_prefers_version_pinned_metadata(self):
        # prisma@7.10.1 lives in prisma/orm; `latest` points at prisma-cli.
        def fake_npm(spec, *fields):
            return {
                "prisma@7.10.1": json.dumps({"url": "https://github.com/prisma/orm.git", "directory": "packages/cli"}),
                "prisma": json.dumps({"url": "https://github.com/prisma/prisma-cli.git"}),
            }.get(spec, "")

        fd.npm_view = fake_npm
        self.assertEqual(fd.resolve_github_repo("prisma", "auto", "7.10.1"), ("prisma/orm", "packages/cli", "npm"))
        self.assertEqual(fd.resolve_github_repo("prisma", "auto", "9.9.9"), ("prisma/prisma-cli", None, "npm"))

    def test_npm_known_package_does_not_fall_through(self):
        fd.npm_view = lambda spec, *f: json.dumps({"url": "https://gitlab.com/a/b.git"})
        self.assertIsNone(fd.resolve_github_repo("x", "auto"))
        self.assertFalse(self.pypi_called)

    def test_unknown_on_npm_falls_through_to_pypi(self):
        fd.npm_view = lambda spec, *f: ""
        self.assertEqual(fd.resolve_github_repo("x", "auto"), ("someone/unrelated", None, "pypi"))


class PrereleaseOrderingTests(unittest.TestCase):
    def test_numeric_identifiers_compare_numerically(self):
        self.assertGreater(fd.parse_semver("7.10.0-dev.10"), fd.parse_semver("7.10.0-dev.9"))

    def test_numeric_sorts_before_alphanumeric(self):
        self.assertLess(fd.parse_semver("1.0.0-1"), fd.parse_semver("1.0.0-alpha"))

    def test_semver_spec_example_chain(self):
        chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                 "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0"]
        parsed = [fd.parse_semver(v) for v in chain]
        self.assertEqual(parsed, sorted(parsed))

    def test_format_roundtrip(self):
        for v in ("1.2.3", "8.0.0-rc.23", "@scope/pkg@1.0.0-beta.1"):
            self.assertEqual(fd.format_semver(fd.parse_semver(v)), v.rsplit("@", 1)[-1])
        self.assertTrue(fd.is_prerelease(fd.parse_semver("1.0.0-rc.1")))
        self.assertFalse(fd.is_prerelease(fd.parse_semver("1.0.0")))


CHANGELOG = """# radix-ui

## 1.8.2-rc.1

- unreleased thing

## 1.8.1

### Patch Changes

- fixed callback props

## 1.8.0

### Major Changes

- removed asChild default

## 1.7.0

- old stuff

## 1.6.0
"""


class SliceChangelogTests(unittest.TestCase):
    def test_slices_exactly_the_range(self):
        out = fd.slice_changelog(CHANGELOG, fd.parse_semver("1.7.0"), fd.parse_semver("1.8.1"))
        self.assertTrue(out.startswith("## 1.8.1"))
        self.assertIn("removed asChild default", out)
        self.assertNotIn("unreleased thing", out)
        self.assertNotIn("old stuff", out)

    def test_none_when_no_heading_in_range(self):
        self.assertIsNone(fd.slice_changelog(CHANGELOG, fd.parse_semver("2.0.0"), fd.parse_semver("2.1.0")))

    def test_keepachangelog_headings(self):
        text = "## [Unreleased]\n- x\n## [3.1.0] - 2026-10-01\n- new\n## [3.0.0] - 2026-01-01\n- base\n"
        out = fd.slice_changelog(text, fd.parse_semver("3.0.0"), fd.parse_semver("3.1.0"))
        self.assertIn("new", out)
        self.assertNotIn("base", out)

    def test_version_inside_text_is_not_a_boundary(self):
        text = "## 2.0.0\n### Notes\n- requires node 1.0.0 or later\n## 1.0.0\n- base\n"
        out = fd.slice_changelog(text, fd.parse_semver("1.0.0"), fd.parse_semver("2.0.0"))
        self.assertIn("requires node", out)
        self.assertNotIn("base", out)


class FakeGh:
    """Stands in for `gh_api` so _do_diff can be exercised without gh/network.
    `calls` records ("list" | "view" | "ref" | "compare", detail) tuples."""

    def __init__(self, releases=(), bodies=None, tags=(), compare=None):
        self.releases, self.bodies, self.tags, self.compare = list(releases), bodies or {}, set(tags), compare
        self.calls = []

    def __call__(self, path):
        from urllib.parse import unquote
        if "/releases/tags/" in path:
            tag = unquote(path.split("/releases/tags/", 1)[1])
            self.calls.append(("view", tag))
            return ({"body": self.bodies[tag]}, "") if tag in self.bodies else (None, "HTTP 404")
        if "/releases?" in path:
            page = int(path.rsplit("page=", 1)[1])
            self.calls.append(("list", page))
            chunk = self.releases[(page - 1) * 100:page * 100]
            return [{"tag_name": t} for t in chunk], ""
        if "/git/ref/tags/" in path:
            tag = unquote(path.split("/git/ref/tags/", 1)[1])
            self.calls.append(("ref", tag))
            return ({"ref": f"refs/tags/{tag}"}, "") if tag in self.tags else (None, "HTTP 404")
        if "/compare/" in path and self.compare:
            self.calls.append(("compare", path))
            return self.compare, ""
        return None, "unexpected"


class DoDiffTests(unittest.TestCase):
    def setUp(self):
        self._real = (fd.gh_api, fd.resolve_github_repo, fd.npm_published_versions, fd._fetch_raw)
        fd.resolve_github_repo = lambda lib, eco="auto", ver=None: ("o/r", self.directory, "npm")
        fd.npm_published_versions = lambda lib: self.published
        fd._fetch_raw = lambda repo, ref, path: self.raw.get((ref, path))
        self.directory, self.published, self.raw = None, [], {}

    def tearDown(self):
        fd.gh_api, fd.resolve_github_repo, fd.npm_published_versions, fd._fetch_raw = self._real

    def test_direct_lookup_skips_release_listing(self):
        self.published = ["16.4.0", "16.4.1", "16.4.2", "16.5.0-canary.1"]
        gh = fd.gh_api = FakeGh(bodies={"v16.4.1": "## Breaking\n- x", "v16.4.2": "fixes"})
        code, r = fd._do_diff("next", "16.4.0", "16.4.2")
        self.assertEqual(code, 0)
        self.assertEqual(r["lookup"], "direct")
        self.assertEqual([x["tag"] for x in r["releases"]], ["v16.4.1", "v16.4.2"])
        self.assertEqual(len(r["releases"][0]["breaking_blocks"]), 1)
        self.assertFalse(any(c[0] == "list" for c in gh.calls))

    def test_monorepo_tries_pkg_at_version_first(self):
        self.directory, self.published = "packages/ai", ["6.0.0", "6.0.1"]
        gh = fd.gh_api = FakeGh(bodies={"ai@6.0.1": "patch"})
        _, r = fd._do_diff("ai", "6.0.0", "6.0.1")
        self.assertEqual(r["releases"][0]["tag"], "ai@6.0.1")
        views = [c[1] for c in gh.calls if c[0] == "view"]
        self.assertEqual(views[0], "ai@6.0.1")

    def test_listing_excludes_prereleases_unless_asked(self):
        fd.gh_api = FakeGh(
            releases=["7.10.0-dev.1", "7.10.0", "7.10.1", "7.9.0"],
            bodies={"7.10.0-dev.1": "dev", "7.10.0": "a", "7.10.1": "b"},
        )
        _, r = fd._do_diff("prisma", "7.9.0", "7.10.1")
        self.assertEqual([x["version"] for x in r["releases"]], ["7.10.0", "7.10.1"])
        _, r = fd._do_diff("prisma", "7.10.0-dev.0", "7.10.1")
        self.assertIn("7.10.0-dev.1", [x["version"] for x in r["releases"]])

    def test_changelog_fallback_from_default_branch_when_no_tags(self):
        self.directory = "packages/react/radix-ui"
        self.raw = {("HEAD", "packages/react/radix-ui/CHANGELOG.md"): ("u", CHANGELOG)}
        fd.gh_api = FakeGh()
        code, r = fd._do_diff("radix-ui", "1.7.0", "1.8.1")
        fb = r["changelog_fallback"]
        self.assertEqual(code, 0)
        self.assertFalse(fb["pinned"])
        self.assertTrue(fb["sliced"])
        self.assertEqual(len(fb["breaking_blocks"]), 1)
        self.assertEqual(len(fd.diff_breaking_blocks(r)), 1)

    def test_default_branch_changelog_without_range_heading_is_rejected(self):
        self.raw = {("HEAD", "CHANGELOG.md"): ("u", "# Changelog\n## 0.1.0\n- ancient\n")}
        fd.gh_api = FakeGh()
        code, r = fd._do_diff("x", "1.7.0", "1.8.1")
        self.assertEqual(code, 1)
        self.assertIsNone(r["changelog_fallback"])
        self.assertIn("no tag for 1.7.0, 1.8.1", r["error"])

    def test_commits_fallback_when_tags_but_no_notes(self):
        fd.gh_api = FakeGh(
            tags={"7.10.0", "7.10.1"},
            compare={"total_commits": 2, "commits": [
                {"commit": {"message": "fix(client): a"}},
                {"commit": {"message": "feat!: drop node 18\n\nbody"}},
            ]},
        )
        code, r = fd._do_diff("prisma", "7.10.0", "7.10.1")
        cf = r["commits_fallback"]
        self.assertEqual(code, 0)
        self.assertEqual((cf["base"], cf["head"]), ("7.10.0", "7.10.1"))
        self.assertEqual(cf["breaking_blocks"], ["feat!: drop node 18"])

    def test_swapped_range_is_normalized(self):
        self.published = ["1.0.0", "1.1.0"]
        fd.gh_api = FakeGh(bodies={"v1.1.0": "x"})
        _, r = fd._do_diff("x", "1.1.0", "1.0.0")
        self.assertEqual((r["from"], r["to"]), ("1.0.0", "1.1.0"))
        self.assertEqual(len(r["releases"]), 1)

    def test_types_packages_short_circuit_without_network(self):
        gh = fd.gh_api = FakeGh()
        code, r = fd._do_diff("@types/node", "26.6.4", "26.6.5")
        self.assertEqual(code, 0)
        self.assertIn("DefinitelyTyped", r["no_notes"])
        self.assertIsNone(r["error"])
        self.assertEqual(gh.calls, [])

    def test_invalid_semver(self):
        code, r = fd._do_diff("x", "latest", "1.0.0")
        self.assertEqual(code, 1)
        self.assertIn("invalid semver", r["error"])


class FlagBreakingExitCodeTests(unittest.TestCase):
    """CI-gate contract: --flag-breaking-only exits 1 iff a breaking bump
    survives the filter. Runs cmd_audit in a temp git repo with _do_diff
    mocked, so no network and no gh dependency."""

    def _run_audit(self, breaking_blocks, error=None, out=None):
        def fake_do_diff(lib, from_v, to_v, ecosystem="auto"):
            if error:
                return 1, {"library": lib, "from": from_v, "to": to_v, "repo": None,
                           "releases": [], "changelog_fallback": None,
                           "commits_fallback": None, "error": error}
            return 0, {
                "library": lib, "from": from_v, "to": to_v, "repo": "x/y",
                "releases": [{
                    "tag": f"v{to_v}", "version": to_v,
                    "body": "", "breaking_blocks": breaking_blocks,
                }],
                "changelog_fallback": None, "error": None,
            }

        args = argparse.Namespace(
            since=None, include_patch=False, packages=None,
            fetch_diffs=False, flag_breaking_only=True, json=False,
            manifest=None, all_deps=False,
        )
        cwd, real_do_diff = os.getcwd(), fd._do_diff
        try:
            with tempfile.TemporaryDirectory() as tmp:
                os.chdir(tmp)
                env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                       "PATH": os.environ["PATH"], "HOME": tmp}
                subprocess.run(["git", "init", "-q"], check=True, env=env)
                with open("package.json", "w") as f:
                    json.dump({"dependencies": {"zod": "^3.0.0"}}, f)
                subprocess.run(["git", "add", "."], check=True, env=env)
                subprocess.run(["git", "commit", "-qm", "v1"], check=True, env=env)
                with open("package.json", "w") as f:
                    json.dump({"dependencies": {"zod": "^4.0.0"}}, f)
                fd._do_diff = fake_do_diff
                buf = out if out is not None else io.StringIO()
                with contextlib.redirect_stdout(buf):
                    return fd.cmd_audit(args)
        finally:
            fd._do_diff = real_do_diff
            os.chdir(cwd)

    def test_exits_1_when_breaking_bump_found(self):
        self.assertEqual(self._run_audit(["## Breaking\n- gone"]), 1)

    def test_exits_0_when_all_clear(self):
        self.assertEqual(self._run_audit([]), 0)

    def test_unchecked_dep_is_not_all_clear(self):
        out = io.StringIO()
        self.assertEqual(self._run_audit([], error="couldn't resolve 'zod'", out=out), 2)
        self.assertIn("NOT all clear", out.getvalue())
        self.assertIn("zod: 3.0.0 → 4.0.0", out.getvalue())

    def test_header_counts_breaking_bumps(self):
        out = io.StringIO()
        self._run_audit(["## Breaking\n- gone"], out=out)
        self.assertIn("1 bump with breaking-change blocks", out.getvalue())
        self.assertIn("- gone", out.getvalue())


class RuntimeTests(unittest.TestCase):
    def test_normalize_mise_versions(self):
        n = fd.normalize_runtime_version
        self.assertEqual(n("elixir", "1.20.2-otp-28"), "1.20.2")
        self.assertEqual(n("erlang", "28.5"), "28.5.0")
        self.assertEqual(n("erlang", "OTP-28.5"), "28.5.0")
        self.assertEqual(n("node", "26.9.0"), "26.9.0")
        self.assertIsNone(fd.parse_semver(n("erlang", "27.3.4.2")))  # no lossy guess

    def test_runtime_tag_version(self):
        self.assertEqual(fd.runtime_tag_version("erlang", "OTP-28.5")[:3], (28, 5, 0))
        self.assertEqual(fd.runtime_tag_version("bun", "bun-v1.3.2")[:3], (1, 3, 2))
        self.assertEqual(fd.runtime_tag_version("go", "go1.25.4")[:3], (1, 25, 4))
        self.assertIsNone(fd.runtime_tag_version("go", "weekly.2011-01-01"))
        self.assertIsNone(fd.runtime_tag_version("erlang", "v28.5.0"))

    def test_tag_candidates_unpadded_for_erlang(self):
        self.assertEqual(fd._tag_candidates("erlang", "28.5.0", "runtime"), ["OTP-28.5.0", "OTP-28.5"])
        self.assertEqual(fd._tag_candidates("node", "26.9.1", "runtime"), ["v26.9.1"])

    def test_runtimes_beat_npm_name_collisions(self):
        real = fd._npm_repository
        fd._npm_repository = lambda lib, ver: ("https://github.com/aredridel/node-bin-gen", None)
        try:
            self.assertEqual(fd.resolve_github_repo("node", "auto"), ("nodejs/node", None, "runtime"))
            self.assertEqual(fd.resolve_github_repo("node", "npm"), ("aredridel/node-bin-gen", None, "npm"))
            self.assertIsNone(fd.resolve_github_repo("zod", "runtime"))
        finally:
            fd._npm_repository = real

    def test_diff_erlang_from_mise_versions(self):
        real = (fd.gh_api, fd.resolve_github_repo, fd.npm_published_versions)
        fd.resolve_github_repo = lambda lib, eco="auto", ver=None: ("erlang/otp", None, "runtime")
        fd.npm_published_versions = lambda lib: self.fail("runtimes must not hit npm")
        tags = ["OTP-28.4", "OTP-28.5", "OTP-28.6", "OTP-29.0-rc1", "OTP-27.3.4.2"]
        bodies = {"OTP-28.5": "## Potential Incompatibilities\n- x", "OTP-28.6": "fixes"}
        fd.gh_api = FakeGh(releases=tags, bodies=bodies)
        try:
            code, r = fd._do_diff("erlang", "28.4", "28.6")
        finally:
            fd.gh_api, fd.resolve_github_repo, fd.npm_published_versions = real
        self.assertEqual(code, 0)
        self.assertEqual((r["from"], r["to"]), ("28.4.0", "28.6.0"))
        self.assertEqual([x["tag"] for x in r["releases"]], ["OTP-28.5", "OTP-28.6"])


class CacheTests(unittest.TestCase):
    def setUp(self):
        self._real = (fd.CACHE_TTL_S, fd.CACHE_DIR)
        self._tmp = tempfile.TemporaryDirectory()
        fd.CACHE_DIR = fd.Path(self._tmp.name) / "fresh-docs"
        fd.CACHE_TTL_S = 900

    def tearDown(self):
        fd.CACHE_TTL_S, fd.CACHE_DIR = self._real
        self._tmp.cleanup()

    def test_roundtrip_and_expiry(self):
        fd.cache_put("k", "v")
        self.assertEqual(fd.cache_get("k"), "v")
        path = fd._cache_file("k")
        old = path.stat().st_mtime - 901
        os.utime(path, (old, old))
        self.assertIsNone(fd.cache_get("k"))

    def test_disabled_when_ttl_zero(self):
        fd.CACHE_TTL_S = 0
        fd.cache_put("k", "v")
        self.assertIsNone(fd.cache_get("k"))
        self.assertFalse(fd.CACHE_DIR.exists())


class GhApiTests(unittest.TestCase):
    def setUp(self):
        self._real = (fd._gh_backend, fd._gh_cli_api, fd._http_api, fd.gh_api)
        fd._gh_backend = None

    def tearDown(self):
        fd._gh_backend, fd._gh_cli_api, fd._http_api, fd.gh_api = self._real

    def test_dead_gh_token_falls_back_to_http(self):
        http_calls = []
        fd._gh_cli_api = lambda path: (None, "HTTP 401: Bad credentials (https://api.github.com/)")
        fd._http_api = lambda path: (http_calls.append(path), ({"ok": 1}, ""))[1]
        self.assertEqual(fd.gh_api("repos/o/r"), ({"ok": 1}, ""))
        self.assertEqual(fd._gh_backend, "http")
        fd.gh_api("repos/o/r2")  # sticky: gh is not retried
        self.assertEqual(http_calls, ["repos/o/r", "repos/o/r2"])

    def test_404_from_working_gh_does_not_switch_backend(self):
        fd._gh_cli_api = lambda path: (None, "gh: Not Found (HTTP 404)")
        fd._http_api = lambda path: self.fail("must not fall back on a real 404")
        self.assertEqual(fd.gh_api("repos/o/r/releases/tags/nope")[0], None)
        self.assertEqual(fd._gh_backend, "gh")

    def test_paging_stops_on_short_page_and_caps_unauthenticated(self):
        fd._gh_backend = "http"
        env = os.environ.pop("GH_TOKEN", None), os.environ.pop("GITHUB_TOKEN", None)
        try:
            fd.gh_api = lambda path: ([{}] * 100, "")
            items, err, capped = fd.gh_api_pages("repos/o/r/releases")
            self.assertEqual((len(items), err, capped), (500, "", True))
            fd.gh_api = lambda path: ([{}] * (100 if path.endswith("page=1") else 7), "")
            items, _, capped = fd.gh_api_pages("repos/o/r/releases")
            self.assertEqual((len(items), capped), (107, False))
        finally:
            for k, v in zip(("GH_TOKEN", "GITHUB_TOKEN"), env):
                if v is not None:
                    os.environ[k] = v

    def test_listing_stops_paging_once_past_the_range(self):
        real = (fd.resolve_github_repo, fd.npm_published_versions)
        fd.resolve_github_repo = lambda lib, eco="auto", ver=None: ("o/r", None, "pypi")
        fd.npm_published_versions = lambda lib: []
        newest_first = [f"v2.{i}.0" for i in range(199, -1, -1)] + [f"v1.{i}.0" for i in range(99, -1, -1)]
        gh = fd.gh_api = FakeGh(releases=newest_first, bodies={"v2.199.0": "x"})
        fd._gh_backend = "gh"
        try:
            code, _ = fd._do_diff("x", "2.150.0", "2.199.0")
        finally:
            fd.resolve_github_repo, fd.npm_published_versions = real
        self.assertEqual(code, 0)
        # page 1 still overlaps the range; page 2 is entirely <= from → stop.
        # Page 3 (the v1.x releases) is never fetched.
        self.assertEqual([c for c in gh.calls if c[0] == "list"], [("list", 1), ("list", 2)])


class BreakingHintTests(unittest.TestCase):
    def test_erlang_potential_incompatibility_entries(self):
        body = (
            "# HIGHLIGHTS\n\n- New rand:shuffle/1.\n\n  Own Id: OTP-19826\n\n"
            "- `.` is now last in the code path.\n\n  Own Id: OTP-19842\n\n"
            "  \\*\\*\\* POTENTIAL INCOMPATIBILITY \\*\\*\\*\n\n- Another fix.\n"
        )
        blocks = fd.breaking_blocks_in(body, "erlang/otp")
        self.assertEqual(len(blocks), 1)
        self.assertIn("code path", blocks[0])
        self.assertEqual(fd.breaking_blocks_in(body), [])  # generic rules alone miss it

    def test_node_section_and_semver_major_lines_not_double_counted(self):
        body = (
            "### Notable Changes\n\n#### Deprecations and Removals\n\n"
            "* [abc] - **(SEMVER-MAJOR)** **http**: remove writeHeader\n\n"
            "### Commits\n\n* [def] - **(SEMVER-MAJOR)** **stream**: remove _stream_*\n"
            "* [123] - **fs**: small fix\n"
        )
        blocks = fd.breaking_blocks_in(body, "nodejs/node")
        self.assertEqual(len(blocks), 2)
        self.assertTrue(blocks[0].startswith("#### Deprecations and Removals"))
        self.assertIn("_stream_", blocks[1])

    def test_elixir_numbered_hard_deprecations_heading(self):
        body = "### 1. Enhancements\n- a\n### 4. Hard deprecations\n- `foo/1` removed\n"
        blocks = fd.breaking_blocks_in(body, "elixir-lang/elixir")
        self.assertEqual(len(blocks), 1)
        self.assertIn("foo/1", blocks[0])


class InstalledVersionTests(unittest.TestCase):
    FILES: typing.ClassVar[dict[str, str]] = {
        "bun.lock": '{\n  "packages": {\n    "zod": ["zod@3.23.8", "", {}, "sha512-x"],\n'
                    '    "@types/node": ["@types/node@24.1.0", "", {}, "sha512-y"],\n  }\n}\n',
        "pnpm-lock.yaml": "lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n"
                          "      react:\n        specifier: ^19.0.0\n        version: 19.2.1\n"
                          "      '@tanstack/react-query':\n        specifier: ^5\n        version: 5.90.2(react@19.2.1)\n",
        "yarn.lock": '"lodash@^4.17.0":\n  version "4.17.21"\n  resolved "https://x"\n',
        "mix.lock": '%{\n  "ecto": {:hex, :ecto, "3.13.2", "abc", [:mix], [], "hexpm", "def"},\n}\n',
        "uv.lock": 'version = 1\n\n[[package]]\nname = "Pydantic_Core"\nversion = "2.41.0"\nsource = {}\n',
        "package.json": '{"dependencies": {"left-pad": "^1.3.0", "next": "latest"}}',
    }

    def setUp(self):
        self._cwd, self._tmp = os.getcwd(), tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        for name, body in self.FILES.items():
            with open(name, "w") as f:
                f.write(body)
        self._real_mise = fd._from_mise
        fd._from_mise = lambda lib: None

    def tearDown(self):
        fd._from_mise = self._real_mise
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def test_each_lockfile_format(self):
        iv = fd.installed_version
        self.assertEqual(iv("zod"), ("3.23.8", "bun.lock", "npm"))
        self.assertEqual(iv("@types/node"), ("24.1.0", "bun.lock", "npm"))
        self.assertEqual(iv("react"), ("19.2.1", "pnpm-lock.yaml", "npm"))
        self.assertEqual(iv("@tanstack/react-query"), ("5.90.2", "pnpm-lock.yaml", "npm"))
        self.assertEqual(iv("lodash"), ("4.17.21", "yarn.lock", "npm"))
        self.assertEqual(iv("ecto"), ("3.13.2", "mix.lock", "hex"))
        self.assertEqual(iv("pydantic-core"), ("2.41.0", "uv.lock", "pypi"))  # PEP 503 names
        self.assertEqual(iv("left-pad"), ("1.3.0", "package.json (declared range)", "npm"))
        self.assertIsNone(iv("next"))  # "latest" isn't a version
        self.assertIsNone(iv("nope"))

    def test_node_modules_beats_lockfiles(self):
        os.makedirs("node_modules/zod")
        with open("node_modules/zod/package.json", "w") as f:
            f.write('{"version": "3.24.0"}')
        self.assertEqual(fd.installed_version("zod"), ("3.24.0", "node_modules/zod", "npm"))

    def test_mise_wins_for_runtimes(self):
        fd._from_mise = lambda lib: "26.13.0" if lib == "node" else None
        self.assertEqual(fd.installed_version("node"), ("26.13.0", "mise current", "runtime"))


class ManifestParserTests(unittest.TestCase):
    def test_mise_toml_forms(self):
        text = (
            '[env]\nX = "1"\n\n[tools]\nnode = "26.13.0"\npython = ["3.14.0", "3.10.4"]\n'
            'elixir = { version = "1.20.5-otp-29" }\n"npm:prettier" = "3.6.0"\n\n[tasks.x]\nrun = "y"\n'
        )
        want = {"node": "26.13.0", "python": "3.14.0", "elixir": "1.20.5-otp-29", "npm:prettier": "3.6.0"}
        self.assertEqual(fd._parse_mise_toml(text), want)

    def test_tool_versions(self):
        self.assertEqual(
            fd._parse_tool_versions("elixir 1.20.2-otp-28  # pinned\nerlang 28.5 27.3\n\n"),
            {"elixir": "1.20.2-otp-28", "erlang": "28.5"},
        )

    def test_mix_and_uv_locks(self):
        self.assertEqual(
            fd._parse_mix_lock('%{\n  "ecto": {:hex, :ecto, "3.13.2", "a"},\n  "x": {:git, "u", "b"},\n}'),
            {"ecto": "3.13.2"},
        )
        self.assertEqual(
            fd._parse_python_lock('[[package]]\nname = "httpx"\nversion = "0.28.1"\n'),
            {"httpx": "0.28.1"},
        )

    def test_mise_targets(self):
        t = fd._mise_target
        self.assertEqual(t("node"), ("node", "runtime"))
        self.assertEqual(t("core:python"), ("python", "runtime"))
        self.assertEqual(t("npm:prettier"), ("prettier", "npm"))
        self.assertEqual(t("pipx:black"), ("black", "pypi"))
        self.assertEqual(t("aqua:astral-sh/ruff"), ("astral-sh/ruff", "github"))
        self.assertIsNone(t("cargo:ripgrep"))
        self.assertIsNone(t("jq"))


class MultiManifestAuditTests(unittest.TestCase):
    """audit over mise.toml + mix.lock in a temp git repo, _do_diff mocked."""

    def test_mise_and_mix_lock_bumps(self):
        calls = []

        def fake_do_diff(lib, from_v, to_v, ecosystem="auto"):
            calls.append((lib, from_v, to_v, ecosystem))
            return 0, {"library": lib, "from": from_v, "to": to_v, "repo": "x/y",
                       "releases": [], "changelog_fallback": None, "error": None}

        args = argparse.Namespace(
            since=None, include_patch=True, packages=None, fetch_diffs=True,
            flag_breaking_only=False, json=True, manifest=None, all_deps=False,
        )
        cwd, real = os.getcwd(), fd._do_diff
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "PATH": os.environ["PATH"]}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                os.chdir(tmp)
                env["HOME"] = tmp
                files = {
                    "mise.toml": '[tools]\nelixir = "1.20.2-otp-28"\njq = "1.7.1"\nnode = "lts"\n',
                    "mix.exs": "defp deps, do: [{:ecto, \"~> 3.13\"}]",
                    "mix.lock": '%{\n  "ecto": {:hex, :ecto, "3.13.0", "a"},\n  "decimal": {:hex, :decimal, "2.1.0", "b"},\n}',
                }
                for name, body in files.items():
                    with open(name, "w") as f:
                        f.write(body)
                subprocess.run(["git", "init", "-q"], check=True, env=env)
                subprocess.run(["git", "add", "."], check=True, env=env)
                subprocess.run(["git", "commit", "-qm", "v1"], check=True, env=env)
                with open("mise.toml", "w") as f:
                    f.write('[tools]\nelixir = "1.20.5-otp-29"\njq = "1.8.0"\nnode = "26"\n')
                with open("mix.lock", "w") as f:
                    f.write('%{\n  "ecto": {:hex, :ecto, "3.13.2", "a"},\n  "decimal": {:hex, :decimal, "2.3.0", "b"},\n}')
                fd._do_diff = fake_do_diff
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = fd.cmd_audit(args)
        finally:
            fd._do_diff = real
            os.chdir(cwd)
        report = json.loads(buf.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(set(report["manifests"]), {"mise.toml", "mix.lock"})
        self.assertIn(("elixir", "1.20.2", "1.20.5", "runtime"), calls)
        self.assertIn(("ecto", "3.13.0", "3.13.2", "hex"), calls)
        # decimal is transitive (not in mix.exs) → skipped; node "lts"→"26" isn't diffable
        self.assertNotIn("decimal", [c[0] for c in calls])
        self.assertNotIn("node", [c[0] for c in calls])
        # jq has no known release-notes source → unchecked, not silently clear
        self.assertEqual([u["library"] for u in report["unchecked"]], ["jq [mise.toml]"])


class GeneratedDocsTests(unittest.TestCase):
    def test_libraries_reference_matches_cli_map(self):
        path = os.path.join(os.path.dirname(_PATH), "..", "skills", "fresh-docs", "reference", "libraries.md")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(
                f.read(), fd.libraries_markdown(),
                "reference/libraries.md is stale — run `mise run gen-docs`",
            )

    def test_docs_only_and_llms_maps_are_disjoint(self):
        self.assertFalse(set(fd.LLMS_URL_MAP) & set(fd.DOCS_ONLY))


class LinuxVersionTests(unittest.TestCase):
    def test_pacman_version(self):
        pv = fd.pacman_version
        self.assertEqual(pv("0.57.2-1"), "0.57.2")
        self.assertEqual(pv("1:0.57.2-2"), "0.57.2")             # epoch
        self.assertEqual(pv("0.57.2.r12.gabc1234-1"), "0.57.2")   # AUR -git
        self.assertEqual(pv("0.16-1"), "0.16.0")                  # two-part
        self.assertEqual(pv("1.2.3-1.1"), "1.2.3")                # rebuild pkgrel
        self.assertIsNone(pv("r1234.abcdef-1"))

    def test_binary_and_pacman_probes(self):
        real = fd.run
        outputs = {
            ("pacman", "-Q", "waybar"): "waybar 0.16.0-1",
            ("hyprctl", "version"): "Hyprland 0.57.2 built from branch main at commit abc (tag: v0.57.2)",
            ("kitty", "--version"): "kitty 0.51.1 created by Kovid Goyal",
        }
        fd.run = lambda argv, timeout=15: (outputs.get(tuple(argv), ""), "")
        try:
            self.assertEqual(fd._from_pacman("waybar"), "0.16.0")
            self.assertIsNone(fd._from_pacman("zod"))  # only known tools are probed
            self.assertEqual(fd._from_binary("hyprland"), "0.57.2")
            self.assertEqual(fd._from_binary("kitty"), "0.51.1")
            self.assertIsNone(fd._from_binary("xdg-desktop-portal-hyprland"))  # no CLI
        finally:
            fd.run = real

    def test_aliases(self):
        self.assertEqual(fd.canonical_tool("swaynotificationcenter"), "swaync")
        self.assertEqual(fd.resolve_github_repo("rofi-wayland", "auto"), ("davatorium/rofi", None, "runtime"))


PACMAN_LOG = """\
[2026-11-20T09:00:00+0000] [ALPM] transaction started
[2026-11-20T09:00:01+0000] [ALPM] upgraded hyprland (0.55.0-1 -> 0.56.1-1)
[2026-11-20T09:00:02+0000] [ALPM] transaction completed
[2026-11-30T10:00:00+0000] [ALPM] transaction started
[2026-11-30T10:00:01+0000] [ALPM] upgraded hyprland (0.56.1-1 -> 0.57.2-1)
[2026-11-30T10:00:02+0000] [ALPM] upgraded waybar (0.15.0-2 -> 0.16.0-1)
[2026-11-30T10:00:03+0000] [ALPM] upgraded glibc (2.42-1 -> 2.42-2)
[2026-11-30T10:00:04+0000] [ALPM] installed foot (1.25.0-1)
[2026-11-30T10:00:05+0000] [ALPM] transaction completed
[2026-11-30T11:00:00+0000] [ALPM] transaction started
[2026-11-30T11:00:01+0000] [ALPM] removed foot (1.25.0-1)
[2026-11-30T11:00:02+0000] [ALPM] transaction completed
"""


class SystemAuditTests(unittest.TestCase):
    def test_pacman_log_last_upgrading_transaction(self):
        bumps, window = fd.parse_pacman_log(PACMAN_LOG)
        self.assertEqual(bumps, {
            "hyprland": ("0.56.1", "0.57.2"), "waybar": ("0.15.0", "0.16.0"),
            "glibc": ("2.42.0", "2.42.0"),  # pkgrel-only rebuild: same version, filtered later
        })
        self.assertIn("2026-11-30T10:00", window)

    def test_pacman_log_since_spans_transactions(self):
        bumps, _ = fd.parse_pacman_log(PACMAN_LOG, since="2026-11-01")
        self.assertEqual(bumps["hyprland"], ("0.55.0", "0.57.2"))

    def test_diff_closures(self):
        out = (
            "acl: ∅ → 2.3.2, +612.7 KiB\n"
            "hyprland: 0.56.1 → 0.57.2, +1.2 MiB\n"
            "kitty: 0.50.0, 0.51.0 → 0.51.1\n"
            "old-thing: 1.0 → ∅, -10 KiB\n"
        )
        self.assertEqual(fd.parse_diff_closures(out), {
            "hyprland": ("0.56.1", "0.57.2"), "kitty": ("0.51.0", "0.51.1"),
        })

    def test_nixos_generations(self):
        with tempfile.TemporaryDirectory() as tmp:
            for n in ("system-9-link", "system-10-link", "system", "default-1-link"):
                open(os.path.join(tmp, n), "w").close()
            self.assertEqual(fd._nixos_generations(tmp), [9, 10])

    def _audit(self, flag):
        calls = []

        def fake_do_diff(lib, from_v, to_v, ecosystem="auto"):
            calls.append((lib, from_v, to_v, ecosystem))
            return 0, {"library": lib, "from": from_v, "to": to_v, "repo": "x/y", "releases": [],
                       "changelog_fallback": None, "commits_fallback": None, "error": None}

        args = argparse.Namespace(
            since=None, include_patch=False, packages=None, fetch_diffs=True,
            flag_breaking_only=False, json=True, manifest=None, all_deps=False,
            pacman=flag == "pacman", nixos=flag == "nixos",
        )
        real = (fd._do_diff, fd.PACMAN_LOG, fd.run, fd.NIX_SYSTEM_PROFILES)
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "pacman.log")
            with open(log, "w") as f:
                f.write(PACMAN_LOG)
            for n in ("system-41-link", "system-42-link"):
                open(os.path.join(tmp, n), "w").close()
            closures = "hyprland: 0.56.1 → 0.57.2, +1 MiB\nswaynotificationcenter: 0.12.5 → 0.12.7\nglibc: 2.42 → 2.43\n"
            fd._do_diff, fd.PACMAN_LOG, fd.NIX_SYSTEM_PROFILES = fake_do_diff, log, tmp
            fd.run = lambda argv, timeout=15: (closures, "") if "diff-closures" in argv else ("", "")
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    code = fd.cmd_audit(args)
            finally:
                fd._do_diff, fd.PACMAN_LOG, fd.run, fd.NIX_SYSTEM_PROFILES = real
        return code, json.loads(buf.getvalue()), calls

    def test_audit_pacman(self):
        code, report, calls = self._audit("pacman")
        self.assertEqual(code, 0)
        self.assertEqual(sorted(c[0] for c in calls), ["hyprland", "waybar"])
        self.assertEqual(report["other_upgrades"], 1)  # glibc: no known repo, not "unchecked"
        self.assertEqual(report["unchecked"], [])

    def test_audit_nixos_generations(self):
        code, report, calls = self._audit("nixos")
        self.assertEqual(code, 0)
        self.assertEqual(report["from_ref"], "system-41")
        # nixpkgs attr swaynotificationcenter → the swaync tool; patch bumps skipped by default
        self.assertEqual(calls, [("hyprland", "0.56.1", "0.57.2", "runtime")])


class HyprWikiTests(unittest.TestCase):
    def test_pick_snapshot(self):
        snaps = ["0.57.0", "0.56.0", "0.50.0"]
        self.assertEqual(fd.pick_hypr_snapshot("0.56.3", snaps)[0], "0.56.0")
        self.assertIsNone(fd.pick_hypr_snapshot("0.58.1", snaps)[0])       # too new → latest git
        self.assertEqual(fd.pick_hypr_snapshot(None, snaps)[0], "0.57.0")  # not installed
        self.assertEqual(fd.pick_hypr_snapshot("0.40.0", snaps)[0], "0.50.0")
        self.assertIsNone(fd.pick_hypr_snapshot("0.57.0", [])[0])

    def test_old_and_new_sitemaps_normalize(self):
        sitemap = (
            "<loc>https://wiki.hyprland.org/0.50.0/Configuring/Binds/</loc>"
            "<loc>https://wiki.hypr.land/0.57.0/configuring/core/binds/</loc>"
            "<loc>https://wiki.hypr.land/0.57.0/</loc>"
        )
        self.assertEqual(fd.hypr_paths(sitemap), ["configuring/binds/", "configuring/core/binds/"])


class WikiTests(unittest.TestCase):
    def test_redirect_followed_and_search_fallback(self):
        pages = {
            "https://wiki.archlinux.org/index.php?title=Hyprland_wiki&action=raw": "",
            "https://wiki.archlinux.org/index.php?title=Hyprland&action=raw": "#REDIRECT [[Hyprland (compositor)]]",
            "https://wiki.archlinux.org/index.php?title=Hyprland_%28compositor%29&action=raw": "== Install ==\nhyprland pkg\n",
        }

        def fake_get(url):
            if url in pages:
                return pages[url]
            if "opensearch" in url:
                return json.dumps(["q", ["Hyprland"], [], []])
            raise OSError("404")

        real = fd.http_get
        fd.http_get = fake_get
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                code = fd.cmd_wiki(argparse.Namespace(wiki="arch", page=["hyprland", "wiki"], grep=None, search=False))
        finally:
            fd.http_get = real
        self.assertEqual(code, 0)
        self.assertIn("hyprland pkg", buf.getvalue())


class ManTests(unittest.TestCase):
    def test_section_url_and_404_hint(self):
        seen = []

        def fake_get(url):
            seen.append(url)
            if url.endswith("mako.5.txt"):
                return "mako(5)\n  default-timeout=0\n"
            raise fd.HTTPError(url, 404, "nf", {}, None)

        real = fd.http_get
        fd.http_get = fake_get
        err = io.StringIO()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                ok = fd.cmd_man(argparse.Namespace(page="mako", section="5", grep="timeout"))
            with contextlib.redirect_stderr(err):
                missing = fd.cmd_man(argparse.Namespace(page="nope", section=None, grep=None))
        finally:
            fd.http_get = real
        self.assertEqual((ok, missing), (0, 1))
        self.assertEqual(seen[0], "https://man.archlinux.org/man/mako.5.txt")
        self.assertIn("--section", err.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
