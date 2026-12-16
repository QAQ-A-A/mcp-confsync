# mcp-confsync

**一份主配置，同步到你用的每一个 AI 编程工具。**

同时使用多个 AI 编程工具时，同一批 MCP server 要在好几个地方各配一遍，
而且每个工具的配置文件路径和格式都不一样。

mcp-confsync 只维护一份主配置
（`~/.config/mcp-confsync/servers.json`），一条命令同步到所有工具。

## 安装

需要 Python 3.10+（推荐 3.11+，读 Codex 的 TOML 配置要用标准库
`tomllib`），无第三方依赖。

```bash
pipx install git+https://github.com/QAQ-A-A/mcp-confsync
# 或 pip install git+https://github.com/QAQ-A-A/mcp-confsync（PyPI 版即将发布）
```

从源码安装：`git clone` 后在仓库目录执行 `pip install -e .`。

## 快速开始

已经在某个工具里配好了 MCP server？直接导入成主配置：

```bash
mcp-confsync import --from cursor   # 也可以是 claude-code、codex 等
```

或从示例开始：`mcp-confsync init`，然后编辑主配置。每个 server
二选一：本地型（`command` + 可选 `args`/`env`）或远程型
（`url` + 可选 `headers`）。

```bash
mcp-confsync sync --dry-run   # 预览将发生的变更，不写文件
mcp-confsync sync             # 同步到所有工具
mcp-confsync doctor           # 检查各工具是否与主配置一致
mcp-confsync list             # 列出主配置里的 server
```

## 支持的工具

| 目标名称 | 工具 | 配置文件 | server 所在的键或表 |
|----------|------|----------|--------------------|
| `claude-code` | Claude Code | `~/.claude.json` | `mcpServers` |
| `codex` | Codex | `~/.codex/config.toml` | `[mcp_servers.*]` |
| `antigravity` | Antigravity / Gemini | `~/.gemini/config/mcp_config.json` | `mcpServers` |
| `gemini-cli` | Gemini CLI | `~/.gemini/settings.json` | `mcpServers` |
| `cursor` | Cursor | `~/.cursor/mcp.json` | `mcpServers` |
| `vscode` | VS Code | 用户级 `mcp.json`（路径随系统而异） | `servers` |
| `claude-desktop` | Claude Desktop | `claude_desktop_config.json`（见下表） | `mcpServers` |
| `windsurf` | Windsurf | `~/.codeium/windsurf/mcp_config.json` | `mcpServers` |
| `zed` | Zed | 用户级 `settings.json`（见下表） | `context_servers` |

远程地址会自动转换为各工具使用的字段，如 Claude Code 的 `type: "http"`
和 `url`、Antigravity 的 `serverUrl`、Gemini CLI 的 `httpUrl`。
Codex 的请求头使用 `http_headers`。

### Claude Desktop、Windsurf 和 Zed

这三个工具的本地 stdio 条目都直接使用 `command`，可选 `args` 和 `env`。
同步、检查和导入时均使用上表中的目标名称。

```bash
mcp-confsync sync --dry-run --target claude-desktop --target windsurf --target zed
mcp-confsync doctor --target zed
mcp-confsync import --from windsurf
```

| 工具 | macOS | Windows | Linux |
|------|-------|---------|-------|
| [Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers) | `~/Library/Application Support/Claude/claude_desktop_config.json` | `%APPDATA%\Claude\claude_desktop_config.json` | `~/.config/Claude/claude_desktop_config.json` |
| [Windsurf](https://developers.part3.io/docs/mcp/setup/windsurf/) | `~/.codeium/windsurf/mcp_config.json` | `%USERPROFILE%\.codeium\windsurf\mcp_config.json` | `~/.codeium/windsurf/mcp_config.json` |
| [Zed](https://github.com/zed-industries/zed/blob/main/crates/paths/src/paths.rs) | `~/.config/zed/settings.json` | `%APPDATA%\Zed\settings.json` | `$XDG_CONFIG_HOME/zed/settings.json` （默认为 `~/.config/zed/settings.json`） |

- **Claude Desktop** 的本地文件只配置 stdio。远程 server 请通过
  [Claude 连接器](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)
  添加。同步、预览、检查和导入时会警告并跳过远程条目。即使用了
  `--prune`，也会保留同名的本地条目。如果主配置只有远程 server，
  同步时不会新建文件，`doctor` 也不会因此报错。
- **Windsurf** 的远程条目使用 `serverUrl` 和可选的 `headers`。
  默认使用经典版 Windsurf 编辑器的路径，请先确认当前版本打开的文件。
  [Devin Local](https://docs.devin.ai/cli/extensibility/mcp/configuration)
  的文档使用不同的路径，远程地址字段为 `url`。
- **[Zed](https://zed.dev/docs/ai/mcp)** 的远程条目使用 `url` 和可选的
  `headers`。支持带注释和尾随逗号的配置文件。同步会保留顶层
  `context_servers` 对象以外的文本。更新时会重写整个对象，内部注释
  会丢失，可从备份中找回。

可用环境变量 `MCP_CONFSYNC_CLAUDE_DESKTOP_PATH`、
`MCP_CONFSYNC_WINDSURF_PATH` 或 `MCP_CONFSYNC_ZED_PATH` 指定文件路径。
用 `--home` 或 `MCP_CONFSYNC_HOME` 切换到其他主目录时，未单独指定路径的
工具使用该目录下的 Linux 默认路径。

## 编辑主配置

用 `add` 添加本地或远程 server。主配置文件不存在时会自动创建。

```text
mcp-confsync add NAME --command CMD [--arg A]... [--env K=V]... [--force]
mcp-confsync add NAME --url URL [--header K=V]... [--force]
mcp-confsync remove NAME
```

`--arg`、`--env` 和 `--header` 都可以重复使用。以短横线开头的参数
可写成 `--arg=-y` 或 `--arg=--verbose`。值中有空格时，请用引号
括住整个 `K=V`。

```bash
mcp-confsync add files --command npx --arg=-y \
  --arg @modelcontextprotocol/server-filesystem --arg /path/to/allow --env LANG=C
mcp-confsync add docs --url https://example.com/mcp --header "X-Client=Docs CLI"
mcp-confsync add docs --url https://example.org/mcp --force
mcp-confsync remove docs
```

同名 server 已存在时，须加 `--force` 才能替换整个条目。
`remove` 找不到指定名称时会报错。两个命令都只修改主配置，写入前会
备份已有文件。全局选项放在子命令之前，`--config PATH` 指定主配置
文件，`--home DIR` 指定查找默认主配置和工具配置时使用的主目录。

运行 `sync` 同步新增和修改的条目。要从工具配置中删除条目，请先用
`sync --dry-run --prune` 预览。**`sync --prune` 会从所选工具中删除
所有未列入主配置的 server**。

## 合并与备份策略

- 只动 MCP 段：JSON 里的其他键、Codex `config.toml` 里的非 MCP
  内容（模型设置、项目信任、注释）原样保留；
- 目标里有、主配置里没有的 server 默认保留，加 `--prune` 才删除；
- server 条目里你自己加的额外字段（如 `timeout`）会保留；
- 写入前自动备份为同目录 `<文件名>.bak-<时间戳>`；已同步的文件
  不重写；
- 解析不了的配置文件绝不覆盖，只报错；
- 目标文件或目录不存在时自动创建。

注意：更新 Codex 的某个 server 时，它的 `[mcp_servers.<名字>]`
段会重新生成，段内注释会丢失（备份文件里还在）；不在主配置里的
server 段则原样保留，包括注释。

## 安全

主配置和各目标配置的 `env`/`headers` 里可能有密钥。
**不要把 `~/.config/mcp-confsync/servers.json` 提交到 git**，
`.bak-*` 备份文件也要同等对待。本工具不联网，输出中不会打印
`env`/`headers` 的值。命令行参数可能出现在 shell 历史记录或进程列表中，
建议直接编辑主配置文件来填写密钥。

## 路线图

- 按工具同步不同的 server 子集
- 项目级配置（`.mcp.json` 等）

许可证：MIT，见 [LICENSE](LICENSE)。英文完整文档见
[README.md](README.md)。
