import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build  # noqa: E402

REPO = "alice/cool-plugin"
ZIP_URL = "https://example.test/cool-plugin-1.2.0.zip"


def elf(machine, little=True):
    head = bytearray(64)
    head[:4] = b"\x7fELF"
    head[4] = 2
    head[5] = 1 if little else 2
    head[18:20] = machine.to_bytes(2, "little" if little else "big")
    return bytes(head)


def make_zip(files, symlinks=()):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
        for name in symlinks:
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o120777 << 16)
            zf.writestr(info, "target")
    return buf.getvalue()


PLUGIN_JSON = json.dumps({
    "name": "Cool Plugin", "author": "Alice", "flags": ["root", "debug"], "api_version": 1,
    "publish": {"tags": ["b", "a"], "description": "Does cool things.", "image": "https://example.test/i.png"},
})
GOOD_ZIP = make_zip({
    "Cool Plugin/plugin.json": PLUGIN_JSON,
    "Cool Plugin/package.json": json.dumps({"version": "1.2.0"}),
    "Cool Plugin/bin/tool": elf(0x3E),
    "Cool Plugin/bin/tool-arm": elf(0xB7),
    "Cool Plugin/dist/index.js": "console.log(1)",
})


def asset(name, data=None, digest=True, url=ZIP_URL):
    a = {"name": name, "browser_download_url": url, "size": len(data or b"")}
    if digest:
        a["digest"] = "sha256:" + hashlib.sha256(data or b"").hexdigest()
    return a


def release(tag, assets, published, draft=False, prerelease=False):
    return {"tag_name": tag, "draft": draft, "prerelease": prerelease, "assets": assets, "published_at": published}


def fake_fetch(responses):
    def fetch(url, limit):
        if url not in responses:
            raise OSError(f"no fixture for {url}")
        body = responses[url]
        return body if isinstance(body, bytes) else json.dumps(body).encode()
    return fetch


def standard_releases(zip_data=GOOD_ZIP):
    return [
        release("v1.3.0-beta", [asset("cool-plugin-1.3.0.zip", b"x")], "2026-03-01T00:00:00Z", prerelease=True),
        release("v1.2.5", [asset("cool-plugin-1.2.5.zip", b"y")], "2026-02-15T00:00:00Z", draft=True),
        release("v1.2.0", [asset("cool-plugin-1.2.0.zip", zip_data), asset("SHA256SUMS.txt", b"z")], "2026-02-01T00:00:00Z"),
        release("v1.1.0", [asset("cool-plugin-1.1.0.zip", b"old", digest=False)], "2026-01-15T00:00:00Z"),
        release("v1.0.0", [asset("cool-plugin-1.0.0.zip", b"older", url="https://example.test/1.0.0.zip")], "2026-01-01T00:00:00Z"),
    ]


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def manifest(self, slug="cool-plugin", **extra):
        m = {"repo": REPO, "asset": r"cool-plugin-[0-9.]+\.zip", "ai": "partly", "tags": []}
        m.update(extra)
        (self.dir / f"{slug}.json").write_text(json.dumps(m), encoding="utf-8")

    def run_build(self, releases=None, zip_data=GOOD_ZIP, repo_meta=None):
        responses = {
            f"{build.API}/repos/{REPO}": repo_meta or {"license": {"spdx_id": "MIT"}},
            f"{build.API}/repos/{REPO}/releases?per_page=100": releases if releases is not None else standard_releases(),
            ZIP_URL: zip_data,
        }
        with contextlib.redirect_stderr(io.StringIO()) as err:
            doc = build.build(self.dir, fake_fetch(responses), "2026-04-01T00:00:00Z")
        return doc, err.getvalue()

    def test_full_entry(self):
        self.manifest()
        doc, log = self.run_build()
        self.assertEqual(doc["format"], "decky-reloaded-list")
        (p,) = doc["plugins"]
        self.assertEqual(p["id"], build.plugin_id("cool-plugin"))
        self.assertEqual(p["name"], "Cool Plugin")
        self.assertEqual(p["author"], "Alice")
        self.assertTrue(p["root"])
        self.assertEqual(p["api_version"], 1)
        self.assertEqual(p["arch"], ["aarch64", "x86_64"])
        self.assertEqual(p["license"], "MIT")
        self.assertEqual(p["ai"], "partly")
        self.assertEqual(p["tags"], ["a", "b"])
        self.assertEqual(p["description"], "Does cool things.")
        self.assertEqual(p["image_url"], "https://example.test/i.png")
        # prerelease, draft and digest-less versions are left out
        self.assertEqual([v["name"] for v in p["versions"]], ["1.2.0", "1.0.0"])
        self.assertEqual(p["versions"][0]["hash"], hashlib.sha256(GOOD_ZIP).hexdigest())
        self.assertEqual(p["versions"][0]["created"], "2026-02-01T00:00:00Z")
        self.assertIn("v1.1.0", log)

    def test_manifest_overrides(self):
        self.manifest(tags=["z"], description="Mine.")
        p = self.run_build()[0]["plugins"][0]
        self.assertEqual((p["tags"], p["description"]), (["z"], "Mine."))

    def test_no_root_no_binaries(self):
        self.manifest()
        zip_data = make_zip({"p/plugin.json": json.dumps({"name": "P", "flags": [], "api_version": 2}), "p/main.py": "x = 1"})
        rels = [release("1.0", [asset("cool-plugin-1.0.zip", zip_data)], "2026-01-01T00:00:00Z")]
        p = self.run_build(rels, zip_data)[0]["plugins"][0]
        self.assertFalse(p["root"])
        self.assertEqual(p["api_version"], 2)
        self.assertEqual(p["arch"], [])

    def test_digest_mismatch_skips_plugin(self):
        self.manifest()
        with self.assertRaises(SystemExit):
            self.run_build(zip_data=GOOD_ZIP + b"tampered")

    def test_only_versions_without_digest_skips_plugin(self):
        self.manifest()
        rels = [release("1.0", [asset("cool-plugin-1.0.zip", GOOD_ZIP, digest=False)], "2026-01-01T00:00:00Z")]
        with self.assertRaises(SystemExit):
            self.run_build(rels)

    def test_keeps_newest_versions_only(self):
        self.manifest()
        rels = [release(f"1.{i}.0", [asset(f"cool-plugin-1.{i}.0.zip", b"a" if i else GOOD_ZIP)], f"2026-01-{10 + i:02d}T00:00:00Z") for i in range(8)]
        rels[7]["assets"][0] = asset("cool-plugin-1.7.0.zip", GOOD_ZIP)
        p = self.run_build(rels)[0]["plugins"][0]
        self.assertEqual(len(p["versions"]), build.MAX_VERSIONS)
        self.assertEqual(p["versions"][-1]["name"], "1.3.0")

    def test_unsafe_zip_entries_refused(self):
        for files, links in (
            ({"p/plugin.json": PLUGIN_JSON, "../evil": "x"}, ()),
            ({"p/plugin.json": PLUGIN_JSON, "/etc/evil": "x"}, ()),
            ({"p/plugin.json": PLUGIN_JSON}, ("p/link",)),
        ):
            path = self.dir / "z.zip"
            path.write_bytes(make_zip(files, links))
            with self.subTest(files=list(files), links=links), self.assertRaises(build.SkipPlugin):
                build.read_zip(path)

    def test_broken_plugin_is_not_fatal(self):
        self.manifest()
        self.manifest("broken", repo="bob/gone")
        doc, log = self.run_build()
        self.assertEqual([p["repo"] for p in doc["plugins"]], [REPO])
        self.assertIn("broken.json skipped", log)

    def test_bad_manifest_skipped(self):
        self.manifest()
        self.manifest("bad-ai", ai="maybe")
        doc, log = self.run_build()
        self.assertEqual(len(doc["plugins"]), 1)
        self.assertIn("bad-ai.json skipped", log)

    def test_deterministic_output(self):
        self.manifest()
        self.manifest("another")  # same repo, different id
        first = build.dumps(self.run_build()[0])
        second = build.dumps(self.run_build()[0])
        self.assertEqual(first, second)
        self.assertNotIn("\r", first)
        self.assertTrue(first.endswith("}\n"))
        ids = [p["id"] for p in json.loads(first)["plugins"]]
        self.assertEqual(ids, sorted(ids, key=lambda i: (0, i)))  # same name: sorted by id

    def test_elf_arch(self):
        self.assertEqual(build.elf_arch(elf(0xB7, little=False)), "aarch64")
        self.assertIsNone(build.elf_arch(b"MZ" + bytes(30)))


class BlockedTest(unittest.TestCase):
    GOOD = {"repo": "bad/plugin", "reason": {"en": "Steals logins."}, "date": "2026-12-11"}

    def build(self, *entries):
        with tempfile.TemporaryDirectory() as tmp:
            for i, entry in enumerate(entries):
                (Path(tmp) / f"{i}.json").write_text(json.dumps(entry), encoding="utf-8")
            return build.build_blocked(tmp)

    def test_entries_are_copied(self):
        by_name = {"name": "Bad", "author": "Eve", "reason": {"en": "x", "pl": "y"}, "date": "2026-12-11"}
        doc = self.build(self.GOOD, by_name)
        self.assertEqual(doc, {"format": "decky-reloaded-blocked", "version": 1, "blocked": [self.GOOD, by_name]})

    def test_no_entries_is_a_list_too(self):
        self.assertEqual(build.build_blocked("no such folder")["blocked"], [])

    def test_a_mistake_stops_the_build(self):
        for change in (
            {"repo": "no-slash"}, {"repo": None}, {"sha256": "AB"}, {"versions": ["1.0"]}, {"reason": {"pl": "x"}},
            {"reason": "x"}, {"date": "yesterday"}, {"date": None},
        ):
            with self.subTest(change), self.assertRaises(SystemExit):
                self.build({**self.GOOD, **change})
        without = {k: v for k, v in self.GOOD.items() if k != "repo"}
        for given in ({}, {"name": "A"}, {"author": "B"}):
            with self.subTest(given), self.assertRaises(SystemExit):
                self.build({**without, **given})


if __name__ == "__main__":
    unittest.main()
