"""Build plugins.json from the manifests in plugins/ and the authors' GitHub releases, and blocked.json from blocked/.

Usage: python build.py [--out plugins.json] [--manifests plugins] [--blocked-out blocked.json] [--blocked blocked]
Standard library only. Reads GITHUB_TOKEN from the environment if set.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

API = "https://api.github.com"
MAX_VERSIONS = 5
MAX_ZIP_BYTES = 100 * 1024 * 1024
MAX_JSON_BYTES = 10 * 1024 * 1024
TIMEOUT = 30
AI_VALUES = ("yes", "no", "partly")
BLOCKED_BY = ("repo", "sha256", "name", "author")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
REPO_RE = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")
# ELF e_machine values seen on Decky devices and their usual names.
ELF_MACHINES = {0x03: "x86", 0x28: "arm", 0x3E: "x86_64", 0xB7: "aarch64", 0xF3: "riscv"}


class SkipPlugin(Exception):
    """This plugin is left out of the list; the build goes on."""


def warn(msg):
    print(f"warning: {msg}", file=sys.stderr)


def http_get(url, limit):
    """Return the body of a GET request, refusing more than `limit` bytes."""
    headers = {"User-Agent": "decky-reloaded-plugin-list", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith(API + "/"):
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as resp:
        body = resp.read(limit + 1)
    if len(body) > limit:
        raise SkipPlugin(f"{url} is larger than {limit} bytes")
    return body


def plugin_id(slug):
    """Stable numeric id: first 48 bits of SHA-256 of the manifest file name (fits a JS number)."""
    return int(hashlib.sha256(slug.encode()).hexdigest()[:12], 16)


def load_manifest(path):
    slug = path.stem
    if not SLUG_RE.match(slug):
        raise SkipPlugin(f"bad manifest file name {path.name}")
    m = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(m, dict) or not REPO_RE.match(str(m.get("repo", ""))):
        raise SkipPlugin(f"{path.name}: 'repo' must be 'owner/name'")
    if m.get("ai") not in AI_VALUES:
        raise SkipPlugin(f"{path.name}: 'ai' must be one of {AI_VALUES}")
    try:
        re.compile(m.get("asset", ""))
    except (re.error, TypeError) as e:
        raise SkipPlugin(f"{path.name}: bad 'asset' regex: {e}") from None
    if not m.get("asset"):
        raise SkipPlugin(f"{path.name}: 'asset' is required")
    tags = m.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise SkipPlugin(f"{path.name}: 'tags' must be a list of strings")
    for key in ("description", "image_url"):
        if key in m and not isinstance(m[key], str):
            raise SkipPlugin(f"{path.name}: '{key}' must be a string")
    return slug, m


def pick_versions(releases, asset_re, repo):
    """Stable releases with a matching asset that has a sha256 digest, newest first."""
    out = []
    for rel in releases:
        tag = rel.get("tag_name", "?")
        if rel.get("draft") or rel.get("prerelease"):
            continue
        asset = next((a for a in rel.get("assets", []) if re.fullmatch(asset_re, a.get("name", ""))), None)
        if asset is None:
            continue
        digest = asset.get("digest") or ""
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            warn(f"{repo} {tag}: asset {asset['name']} has no sha256 digest, version skipped")
            continue
        out.append({
            "tag": tag,
            "name": tag[1:] if re.match(r"v\d", tag) else tag,
            "hash": digest.removeprefix("sha256:"),
            "artifact": asset["browser_download_url"],
            "size": asset.get("size", 0),
            "created": rel.get("published_at") or rel.get("created_at"),
        })
    out.sort(key=lambda v: v["created"] or "", reverse=True)
    return out[:MAX_VERSIONS]


def safe_name(name):
    p = PurePosixPath(name)
    return not (name.startswith(("/", "\\")) or "\\" in name or ":" in name or ".." in p.parts)


def elf_arch(head):
    """CPU architecture from an ELF header, or None if `head` is not ELF."""
    if len(head) < 20 or head[:4] != b"\x7fELF":
        return None
    machine = int.from_bytes(head[18:20], "little" if head[5] == 1 else "big")
    return ELF_MACHINES.get(machine, f"elf-{machine:#x}")


def read_zip(path):
    """Plugin facts from a release ZIP. Reads entries in memory, never extracts."""
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        for info in infos:
            if not safe_name(info.filename):
                raise SkipPlugin(f"unsafe path in ZIP: {info.filename!r}")
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise SkipPlugin(f"symlink in ZIP: {info.filename!r}")
        manifests = [i for i in infos if PurePosixPath(i.filename).name == "plugin.json" and len(PurePosixPath(i.filename).parts) <= 2]
        if not manifests:
            raise SkipPlugin("no plugin.json at the top of the ZIP")
        top = min(manifests, key=lambda i: len(i.filename))
        root = PurePosixPath(top.filename).parent
        plugin = json.loads(zf.read(top))
        pkg = {}
        pkg_name = str(root / "package.json") if str(root) != "." else "package.json"
        if pkg_name in zf.namelist():
            pkg = json.loads(zf.read(pkg_name))
        arch = set()
        for info in infos:
            if info.is_dir() or info.file_size < 20:
                continue
            with zf.open(info) as f:
                a = elf_arch(f.read(20))
            if a:
                arch.add(a)
    if not isinstance(plugin, dict) or not isinstance(plugin.get("name"), str) or not plugin["name"]:
        raise SkipPlugin("plugin.json has no 'name'")
    return plugin, pkg, sorted(arch)


def fetch_zip(fetch, version, tmpdir):
    if version["size"] > MAX_ZIP_BYTES:
        raise SkipPlugin(f"{version['artifact']} is larger than {MAX_ZIP_BYTES} bytes")
    data = fetch(version["artifact"], MAX_ZIP_BYTES)
    if hashlib.sha256(data).hexdigest() != version["hash"]:
        raise SkipPlugin(f"{version['artifact']}: SHA-256 does not match the release digest")
    path = Path(tmpdir) / "plugin.zip"
    path.write_bytes(data)
    return path


def build_plugin(slug, m, fetch):
    repo = m["repo"]
    meta = json.loads(fetch(f"{API}/repos/{repo}", MAX_JSON_BYTES))
    if meta.get("private") or meta.get("archived"):
        raise SkipPlugin(f"{repo} is private or archived")
    # shortcut: only the first 100 releases are read; enough while MAX_VERSIONS is small.
    releases = json.loads(fetch(f"{API}/repos/{repo}/releases?per_page=100", MAX_JSON_BYTES))
    versions = pick_versions(releases, m["asset"], repo)
    if not versions:
        raise SkipPlugin(f"{repo}: no stable release with a matching asset and digest")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            plugin, pkg, arch = read_zip(fetch_zip(fetch, versions[0], tmp))
        except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeDecodeError) as e:
            raise SkipPlugin(f"{repo}: bad ZIP: {e}") from None
    newest = pkg.get("version") or plugin.get("version")
    if isinstance(newest, str) and newest:
        if newest != versions[0]["name"]:
            warn(f"{repo}: package.json version {newest} differs from tag {versions[0]['tag']}")
        versions[0]["name"] = newest
    publish = plugin.get("publish") if isinstance(plugin.get("publish"), dict) else {}
    lic = (meta.get("license") or {}).get("spdx_id")
    api_version = plugin.get("api_version")
    return {
        "id": plugin_id(slug),
        "name": plugin["name"],
        "author": str(plugin.get("author", "")),
        "description": m.get("description", publish.get("description", "")),
        "tags": sorted(set(m.get("tags") or publish.get("tags") or [])),
        "image_url": m.get("image_url", publish.get("image", "")),
        "versions": [{k: v[k] for k in ("name", "hash", "artifact", "created")} for v in versions],
        "repo": repo,
        "ai": m["ai"],
        "license": lic if lic and lic != "NOASSERTION" else None,
        "root": "root" in (plugin.get("flags") or []),
        "api_version": api_version if isinstance(api_version, int) else None,
        "arch": arch,
    }


def build(manifest_dir, fetch, generated):
    plugins = []
    for path in sorted(Path(manifest_dir).glob("*.json")):
        try:
            slug, m = load_manifest(path)
            plugins.append(build_plugin(slug, m, fetch))
        except (SkipPlugin, OSError, ValueError, KeyError, TypeError) as e:
            warn(f"{path.name} skipped: {e}")
    if not plugins:
        raise SystemExit("error: no valid plugin, plugins.json not written")
    ids = [p["id"] for p in plugins]
    if len(ids) != len(set(ids)):
        raise SystemExit("error: two manifests give the same id, rename one")
    plugins.sort(key=lambda p: (p["name"].lower(), p["id"]))
    return {"format": "decky-reloaded-list", "version": 1, "generated": generated, "plugins": plugins}


def load_blocked(path):
    """One entry of blocked.json. Anything wrong stops the build: an entry left out would leave a harmful plugin allowed."""
    def check(ok, msg):
        if not ok:
            raise SystemExit(f"error: {path.name}: {msg}")

    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise SystemExit(f"error: {path.name}: {e}") from None
    check(isinstance(entry, dict), "must be an object")
    unknown = set(entry) - {*BLOCKED_BY, "reason", "date"}
    check(not unknown, f"unknown fields {sorted(unknown)}")
    given = {key: entry[key] for key in BLOCKED_BY if key in entry}
    check(all(isinstance(v, str) and v for v in given.values()), f"{', '.join(BLOCKED_BY)} must be texts")
    check("repo" not in given or REPO_RE.match(given["repo"]), "'repo' must be 'owner/name'")
    check("sha256" not in given or re.fullmatch(r"[0-9a-f]{64}", given["sha256"]), "'sha256' must be 64 lowercase hex digits")
    check("repo" in given or "sha256" in given or {"name", "author"} <= set(given),
          "needs 'repo', 'sha256', or 'name' with 'author'")
    reason = entry.get("reason")
    check(isinstance(reason, dict) and reason.get("en") and all(isinstance(v, str) for v in reason.values()),
          "'reason' must have a text in 'en'")
    try:
        datetime.date.fromisoformat(entry.get("date", ""))
    except (TypeError, ValueError):
        check(False, "'date' must be YYYY-MM-DD")
    return entry


def build_blocked(folder):
    blocked = [load_blocked(path) for path in sorted(Path(folder).glob("*.json"))]
    return {"format": "decky-reloaded-blocked", "version": 1, "blocked": blocked}


def dumps(doc):
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="plugins.json")
    ap.add_argument("--manifests", default=str(Path(__file__).with_name("plugins")))
    ap.add_argument("--blocked-out", default="blocked.json")
    ap.add_argument("--blocked", default=str(Path(__file__).with_name("blocked")))
    args = ap.parse_args(argv)
    # First: it needs no network, and a mistake in it must show before anything is published.
    blocked = build_blocked(args.blocked)
    Path(args.blocked_out).write_text(dumps(blocked), encoding="utf-8", newline="\n")
    print(f"wrote {args.blocked_out}: {len(blocked['blocked'])} blocked")
    now = datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    doc = build(args.manifests, http_get, now)
    Path(args.out).write_text(dumps(doc), encoding="utf-8", newline="\n")
    print(f"wrote {args.out}: {len(doc['plugins'])} plugins")


if __name__ == "__main__":
    main()
