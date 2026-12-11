# DeckyReloaded plugin list

The plugin list of [DeckyReloaded](https://github.com/DeckyReloaded), a fork of the Decky Loader
plugin loader for the Steam Deck and other SteamOS devices.

There is no store server. Plugin authors publish GitHub releases; a GitHub Actions workflow reads
them every hour, checks each ZIP against its SHA-256 digest and writes one JSON file to branch
`list`:

    https://raw.githubusercontent.com/DeckyReloaded/plugin-list/list/plugins.json

DeckyReloaded reads this file as one of its default sources (the other is DeckyHub), shows the
plugins in its store and installs a version only if the downloaded ZIP matches its `hash`. Each
plugin carries an informative `ai` field (`yes`, `no` or `partly`) that never affects acceptance.

- [FORMAT.md](FORMAT.md): the open format of `plugins.json` and of the manifests.
- [CONTRIBUTING.md](CONTRIBUTING.md): how to add a plugin (one small JSON file per plugin).

The same workflow publishes `blocked.json`, the list of harmful plugins DeckyReloaded refuses to install. A plugin that is only
broken, or that someone does not like, does not belong there.

## License

MIT, for the code and the list data. See [LICENSE](LICENSE). Each plugin keeps its own license,
shown in its `license` field.
