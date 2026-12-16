# mcp-confsync

> **中文简介**：如果你同时用多个 AI 编程工具（Claude Code、Codex、Antigravity/Gemini、Gemini CLI、Cursor、VS Code），每个工具的 MCP server 配置文件路径和格式都不一样，改一处要改六处。mcp-confsync 让你只维护一份主配置，一条命令同步到所有工具；同步只增改主配置里有的 server，不动目标文件里的其他内容，写入前自动备份。完整中文说明见 [README.zh-CN.md](README.zh-CN.md)。

**One master MCP config. Synced to every AI coding tool you use.**

If you use more than one AI coding tool, you maintain the same list of
MCP (Model Context Protocol) servers in several places, each with its
own file path and its own dialect:

- Claude Code wants `mcpServers` in `~/.claude.json`, remote servers as
  `{"type": "http", "url": ...}`
- Codex wants `[mcp_servers.<name>]` tables in `~/.codex/config.toml`
- Antigravity/Gemini wants `mcpServers` in
  `~/.gemini/config/mcp_config.json`, remote servers as `serverUrl`
- Gemini CLI wants `mcpServers` in `~/.gemini/settings.json`, remote
  servers as `httpUrl`
- Cursor wants `mcpServers` in `~/.cursor/mcp.json`
- VS Code wants `servers` (not `mcpServers`) in its user `mcp.json`

Add a server to one tool, forget another, and your tools silently
drift apart. `mcp-confsync` keeps a single master file and pushes it
into each tool's native format.

## Install

Requires Python 3.10+ (3.11+ recommended; reading Codex's TOML config
uses the standard-library `tomllib`). No third-party dependencies.

```bash
pipx install git+https://github.com/QAQ-A-A/mcp-confsync
# or: pip install git+https://github.com/QAQ-A-A/mcp-confsync
```

PyPI release coming soon. From source:

```bash
git clone https://github.com/QAQ-A-A/mcp-confsync
cd mcp-confsync
pip install -e .
```

## Quick start

Already have MCP servers configured in one tool? Import them as your
starting point:

```bash
mcp-confsync import --from cursor     # or claude-code, codex, ...
```

Or start from an example master config:

```bash
mcp-confsync init
```

Either way you get a master config at
`~/.config/mcp-confsync/servers.json`:

```json
{
  "servers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/allow"]
    },
    "markitdown": {
      "command": "uvx",
      "args": ["markitdown-mcp"],
      "env": {"SOME_TOKEN": "..."}
    },
    "example-remote": {
      "url": "https://example.com/mcp",
      "headers": {"Authorization": "Bearer ..."}
    }
  }
}
```

Each server is either **stdio** (`command` + optional `args`/`env`) or
**remote** (`url` + optional `headers`) — exactly one of the two.

Then preview and apply:

```bash
mcp-confsync sync --dry-run   # show what would change, write nothing
mcp-confsync sync             # write to every tool's config
mcp-confsync doctor           # verify everything is in sync
```

## Supported tools

| Target name   | Tool                 | Config file                              | Servers key   |
|---------------|----------------------|------------------------------------------|---------------|
| `claude-code` | Claude Code          | `~/.claude.json`                         | `mcpServers`  |
| `codex`       | Codex                | `~/.codex/config.toml`                   | `[mcp_servers.*]` |
| `antigravity` | Antigravity / Gemini | `~/.gemini/config/mcp_config.json`       | `mcpServers`  |
| `gemini-cli`  | Gemini CLI           | `~/.gemini/settings.json`                | `mcpServers`  |
| `cursor`      | Cursor               | `~/.cursor/mcp.json`                     | `mcpServers`  |
| `vscode`      | VS Code              | user `mcp.json` (platform-specific path) | `servers`     |

Remote-server fields are translated per tool (`url` / `serverUrl` /
`httpUrl` / `type: "http"` + `url`; Codex `http_headers`).

## Commands

```
mcp-confsync init [--force]                 create an example master config
mcp-confsync add NAME --command CMD [--arg A]... [--env K=V]... [--force]
mcp-confsync add NAME --url URL [--header K=V]... [--force]
mcp-confsync remove NAME                    delete a server from the master
mcp-confsync list                           list servers in the master config
mcp-confsync sync [--dry-run] [--prune]
                  [--target NAME ...]       sync into tool configs
mcp-confsync doctor [--target NAME ...]     check targets against the master
mcp-confsync import --from NAME [--force]   import servers from a tool config
```

Place global options before the command. Use `--config PATH` to select
the master file or `--home DIR` to resolve the default master and tool
config paths under another home directory.
Environment overrides: `MCP_CONFSYNC_CONFIG`, `MCP_CONFSYNC_HOME`, and
per-target `MCP_CONFSYNC_<TARGET>_PATH` (e.g.
`MCP_CONFSYNC_CODEX_PATH`).

`doctor` exits non-zero when a target is missing, unparseable, or out
of sync, so it can run in scripts or shell startup checks.

### Edit the master config

`add` creates the master file if needed. Choose either a stdio command
or a remote URL. Repeat `--arg`, `--env`, or `--header` for multiple
values. Use `--arg=-y` or `--arg=--verbose` for flags, and quote
assignments that contain spaces.

```bash
mcp-confsync add files --command npx --arg=-y \
  --arg @modelcontextprotocol/server-filesystem --arg /path/to/allow --env LANG=C
mcp-confsync add docs --url https://example.com/mcp --header "X-Client=Docs CLI"
mcp-confsync add docs --url https://example.org/mcp --force
mcp-confsync remove docs
```

An existing name requires `--force`, which replaces the entire entry.
`remove` fails if the name is missing. Both commands back up the
existing master before writing and leave tool configs alone.
Run `sync` to apply additions and updates. To preview deletions, run
`sync --dry-run --prune` first. **`sync --prune` removes every server
absent from the master** in the selected tools.

## Merge and backup policy

Sync is conservative by design:

- **Only the MCP section is touched.** Other keys in JSON configs and
  all non-MCP content in Codex's `config.toml` (model settings,
  project trust, comments) are preserved as-is.
- **Extra servers are kept.** A server that exists in a tool's config
  but not in the master is left alone — unless you pass `--prune`.
- **Unmanaged fields are kept.** Extra fields you added to a server
  entry (e.g. `timeout`, `disabled`) survive a sync.
- **Backups before writes.** Any existing file that is about to change
  is first copied to `<file>.bak-<timestamp>` in the same directory.
  Files already in sync are not rewritten at all.
- **Unparseable files are never overwritten.** If a target config
  cannot be parsed, sync reports the error and leaves the file alone.
- **Missing files/directories are created** as needed.

One formatting note: when a Codex server entry is updated, its
`[mcp_servers.<name>]` section is regenerated, so comments *inside
that section* are lost (the backup keeps them). Sections for servers
not in the master config are preserved verbatim, comments included.

## Security

The master config (and every target config it writes) may contain
secrets in `env` and `headers`. **Do not commit
`~/.config/mcp-confsync/servers.json` to git**, and treat the `.bak-*`
backup files with the same care as the configs themselves. The tool
makes no network requests and never prints `env`/`headers` values in
its output. Command-line values can appear in shell history or process
listings. Edit the master file directly for sensitive values.

## Development

```bash
python -m unittest discover -s tests -v
```

Tests run entirely inside temporary directories; they never touch
real tool configs.

## Roadmap

- More targets (Claude Desktop, Windsurf, Zed, …) — requests welcome
- Per-target server subsets (sync only some servers to some tools)
- Project-level configs (`.mcp.json`, `.cursor/mcp.json`, …)

## License

MIT — see [LICENSE](LICENSE).
