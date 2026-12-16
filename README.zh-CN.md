# mcp-confsync

**一份主配置，同步到你用的每一个 AI 编程工具。**

同时用多个 AI 编程工具时，同一批 MCP server 要在好几个地方各配一遍，
而且每个工具的配置文件路径和格式都不一样：

- Claude Code：`~/.claude.json` 的 `mcpServers`，远程 server 写
  `{"type": "http", "url": ...}`
- Codex：`~/.codex/config.toml` 的 `[mcp_servers.<名字>]` 段
- Antigravity/Gemini：`~/.gemini/config/mcp_config.json` 的
  `mcpServers`，远程 server 写 `serverUrl`
- Gemini CLI：`~/.gemini/settings.json` 的 `mcpServers`，远程 server
  写 `httpUrl`
- Cursor：`~/.cursor/mcp.json` 的 `mcpServers`
- VS Code：用户目录 `mcp.json` 的 `servers`（注意不是 `mcpServers`）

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

- 更多目标工具（Claude Desktop、Windsurf、Zed 等）
- 按工具同步不同的 server 子集
- 项目级配置（`.mcp.json` 等）

许可证：MIT，见 [LICENSE](LICENSE)。英文完整文档见
[README.md](README.md)。
