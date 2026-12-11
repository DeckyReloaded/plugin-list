# Adding a plugin

1. Publish your plugin as a GitHub release (not a draft, not a prerelease) with the plugin ZIP
   attached as an asset. The ZIP is the usual Decky plugin ZIP: one top folder with `plugin.json`,
   `package.json`, `main.py`, `dist/` and so on.
2. Add `plugins/<name>.json` in a pull request, for example `plugins/my-plugin.json`:

   ```json
   {
     "repo": "you/MyPlugin",
     "asset": "MyPlugin-[0-9.]+\\.zip",
     "ai": "no",
     "tags": []
   }
   ```

   `ai` says whether AI tools wrote a substantial part of the plugin: `yes`, `no` or `partly`.
   Be honest; it is shown to users and never affects acceptance. All fields are described in
   [FORMAT.md](FORMAT.md#manifest-pluginsnamejson).
3. Optional: run `python build.py --manifests plugins --out plugins.json` and check your entry.

New releases are picked up automatically within an hour; you do not need another pull request.

## Review rules

A manifest is merged when:

- the repository is public and the release is a real GitHub release with a ZIP asset that GitHub
  gives a SHA-256 digest;
- the ZIP contains `plugin.json` and is a Decky plugin (not a renamed archive of something else);
- the `asset` regex matches only the plugin ZIP, not checksum files or other assets;
- the plugin does nothing hidden or harmful that its description does not state.

A plugin found to be harmful (it steals data, damages the system on purpose or hides what it does) is added to `blocked/`, see
[FORMAT.md](FORMAT.md#blockedjson-format-version-1). The owner of this repository decides. Please report one in an issue.

There are no rules about the `ai` value: plugins made with or without AI are treated the same.

## Development

Python 3.14, standard library only.

    python -W error -m unittest discover -s tests
    python build.py

`GITHUB_TOKEN` in the environment raises the GitHub API rate limit.
