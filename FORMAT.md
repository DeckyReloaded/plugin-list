# plugins.json format, version 1

`plugins.json` is the plugin list read by DeckyReloaded. It is built by `build.py` from the
manifests in `plugins/` and published on branch `list`:

    https://raw.githubusercontent.com/DeckyReloaded/plugin-list/list/plugins.json

The format is open: any loader or tool may read it, and anyone may host a list in the same format. A plugin can name such a list for its
own updates, in `plugin.json`: `"decky_reloaded": {"updates": "https://example.org/plugins.json"}`. Only the entry with the plugin's
name counts then.

## Top level

```json
{
  "format": "decky-reloaded-list",
  "version": 1,
  "generated": "2026-12-09T11:00:00Z",
  "plugins": [ ... ]
}
```

| Field | Type | Meaning |
|---|---|---|
| `format` | string | Always `decky-reloaded-list`. |
| `version` | number | Format version. A reader must refuse a version it does not know. New optional fields do not change the version. |
| `generated` | string | Build time, ISO 8601 UTC. |
| `plugins` | array | Plugin entries, sorted by name (case-insensitive), then by `id`. |

## Plugin entry

An entry is a superset of the `StorePlugin` object of the official Decky store API, so code that
reads that store can read this list. Readers must ignore fields they do not know.

Fields shared with the Decky store:

| Field | Type | Meaning |
|---|---|---|
| `id` | number | Stable id, see below. |
| `name` | string | `name` from the plugin's `plugin.json`. |
| `author` | string | `author` from `plugin.json`. |
| `description` | string | From the manifest, else `publish.description` in `plugin.json`, else `""`. |
| `tags` | string[] | From the manifest, else `publish.tags` in `plugin.json`. Sorted, no duplicates. |
| `image_url` | string | From the manifest, else `publish.image` in `plugin.json`, else `""`. |
| `versions` | array | Newest first, at most 5. See below. |

Extra fields:

| Field | Type | Meaning |
|---|---|---|
| `repo` | string | GitHub repository, `owner/name`. |
| `ai` | string | `yes`, `no` or `partly`: whether AI tools wrote a substantial part of the plugin, as stated by the author. Informative only; it never affects acceptance. |
| `license` | string or null | SPDX id reported by GitHub for the repository, `null` if unknown. |
| `root` | bool | `true` if `flags` in `plugin.json` contains `root` (the plugin's backend runs as root). |
| `api_version` | number or null | `api_version` from `plugin.json`. |
| `arch` | string[] | CPU architectures of the ELF binaries in the newest ZIP (`x86_64`, `aarch64`, `x86`, `arm`, `riscv`, or `elf-0x..` for others). Empty means no bundled binaries, so any architecture. |

`root`, `api_version` and `arch` describe the newest version.

### Version entry

| Field | Type | Meaning |
|---|---|---|
| `name` | string | Plugin version. For the newest version: `version` from the ZIP's `package.json` (else from `plugin.json`); for older versions: the release tag without a leading `v`. |
| `hash` | string | SHA-256 of the ZIP, lowercase hex. Loaders must check it before installing. |
| `artifact` | string | Download URL of the ZIP (a GitHub release asset). |
| `created` | string | Release publish time, ISO 8601 UTC. |

### id

`id` is the first 12 hex digits (48 bits) of the SHA-256 of the manifest file name without
`.json` (UTF-8), read as a number: `int(sha256(name).hexdigest()[:12], 16)`. It fits a JavaScript number, does not
change between builds and does not depend on the repository name, so a repository can be renamed
or moved without changing the id. Renaming the manifest file changes the id; do not do it.

## What the build accepts

For each manifest the build reads the repository's GitHub releases and keeps a version only if:

- the release is published (not a draft) and is not a prerelease;
- it has an asset whose whole name matches the manifest's `asset` regex;
- GitHub reports a `sha256` digest for that asset (GitHub adds it to assets uploaded since mid-2025).

The ZIP of the newest version is downloaded (at most 100 MB), its SHA-256 is checked against the
digest, and it is read without being extracted or run. It must contain `plugin.json` at the top
or in one top folder, and no absolute paths, `..` parts or symbolic links. A plugin that fails
any check is left out of that build with a warning; the rest of the list is still published.

## Manifest: `plugins/<name>.json`

One small file per plugin. The file name (lowercase letters, digits and `-`, at most 64
characters) gives the `id`.

```json
{
  "repo": "owner/name",
  "asset": "MyPlugin-[0-9.]+\\.zip",
  "ai": "no",
  "tags": [],
  "description": "Optional, replaces publish.description from plugin.json.",
  "image_url": "Optional, replaces publish.image from plugin.json."
}
```

| Field | Required | Meaning |
|---|---|---|
| `repo` | yes | GitHub repository, `owner/name`. |
| `asset` | yes | Python regex matched against the whole release asset name. |
| `ai` | yes | `yes`, `no` or `partly`. |
| `tags` | no | Replaces `publish.tags` from `plugin.json` when not empty. |
| `description` | no | Replaces `publish.description`. |
| `image_url` | no | Replaces `publish.image`. |

# blocked.json format, version 1

`blocked.json` names harmful plugins. DeckyReloaded refuses to install them and turns installed ones off once. It is built
from `blocked/` and published next to `plugins.json`:

    https://raw.githubusercontent.com/DeckyReloaded/plugin-list/list/blocked.json

```json
{
  "format": "decky-reloaded-blocked",
  "version": 1,
  "blocked": [
    {
      "repo": "owner/name",
      "reason": { "en": "Steals Steam logins.", "pl": "Wykrada logowanie do Steama." },
      "date": "2026-12-11"
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `repo` | GitHub repository the plugin is installed from, `owner/name`. |
| `sha256` | SHA-256 of one ZIP, lowercase hex. |
| `name`, `author` | As in the plugin's `plugin.json`. |
| `reason` | Why, by language. `en` is required. |
| `date` | When it was added, `YYYY-MM-DD`. |

- An entry needs `repo`, `sha256`, or `name` together with `author`. All of these that are given must match; upper and lower case
  are the same. A name alone is not enough: it would also hit other people's plugins.
- A plugin from another place than GitHub is not found by `repo`: add a second entry with its `name` and `author`.
- A reader must ignore an entry with a field it does not know: the field may narrow the entry.
- When the file cannot be read, the last good copy counts.

Each entry is one file, `blocked/<name>.json`. The file name does not matter. A mistake in one stops the build, and the lists
published before stay.
