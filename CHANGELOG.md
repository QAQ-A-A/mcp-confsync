# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0] - 2026-12-16

### Added

- Claude Desktop (`claude-desktop`), Windsurf (`windsurf`) and Zed
  (`zed`) targets for sync, dry-run, pruning, doctor and import.
  Claude Desktop skips remote entries with a warning. Windsurf writes
  `serverUrl` and Zed writes `url` for remote servers.
- Support for comments and trailing commas in Zed settings. Sync preserves
  text outside the top-level `context_servers` object.

## [0.2.0] - 2026-12-16

### Added

- `add` creates a stdio or remote server in the master config. Use
  `--force` to replace an existing entry.
- `remove` deletes a named server from the master config and reports
  an error if the name is missing. Both commands back up the existing
  master before writing and leave tool configs untouched.

## [0.1.0] - 2026-12-16

### Added

- Master config at `~/.config/mcp-confsync/servers.json` describing
  stdio (`command`/`args`/`env`) and remote (`url`/`headers`) MCP
  servers once.
- `init` command to create an example master config.
- `list` command to show servers in the master config.
- `sync` command pushing the master config into Claude Code, Codex,
  Antigravity/Gemini, Gemini CLI, Cursor, and VS Code configs, with
  per-tool format translation, `--dry-run`, `--target`, and `--prune`.
- `doctor` command checking each target for existence, parseability,
  and drift from the master config.
- `import` command building the master config from an existing tool
  config.
- Conservative merge policy: non-MCP content preserved, extra servers
  and unmanaged fields kept, timestamped backups before any write,
  unparseable files never overwritten.
