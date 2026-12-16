"""Core logic for mcp-confsync.

One master config file describes every MCP server once; this module
converts that description into each AI coding tool's native format and
merges it into the tool's existing config without touching anything
else in the file.

Standard library only, Python 3.10+. Reading TOML uses ``tomllib``
(Python 3.11+); on 3.10 it falls back to ``tomli`` if installed, and
otherwise TOML targets report a clear error while JSON targets keep
working.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import jsonc

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]

APP_NAME = "mcp-confsync"
ENV_HOME = "MCP_CONFSYNC_HOME"
ENV_CONFIG = "MCP_CONFSYNC_CONFIG"

# Keys this tool manages inside a server entry. Anything else found in
# a target entry (e.g. "timeout", "disabled") is left untouched.
MANAGED_KEYS = {
    "command",
    "args",
    "env",
    "url",
    "httpUrl",
    "serverUrl",
    "type",
    "headers",
    "http_headers",
}


class ConfigError(Exception):
    """Raised for invalid master config or unparseable target files."""


class UnsupportedRemote(ConfigError):
    """The target's config file only supports stdio servers."""


@dataclass(frozen=True)
class Target:
    name: str
    label: str
    fmt: str  # "json" or "toml"
    key: str  # top-level key holding the servers (JSON) / table name (TOML)
    remote_style: str | None  # None for stdio-only config files
    rel_parts: tuple[str, ...]  # relative to home or the OS config directory
    use_config_dir: bool = False

    @property
    def env_var(self) -> str:
        return "MCP_CONFSYNC_" + self.name.upper().replace("-", "_") + "_PATH"


TARGETS: dict[str, Target] = {
    t.name: t
    for t in [
        Target(
            "claude-code", "Claude Code", "json", "mcpServers",
            "type_http", (".claude.json",),
        ),
        Target(
            "codex", "Codex", "toml", "mcp_servers",
            "toml_url", (".codex", "config.toml"),
        ),
        Target(
            "antigravity", "Antigravity / Gemini", "json", "mcpServers",
            "serverUrl", (".gemini", "config", "mcp_config.json"),
        ),
        Target(
            "gemini-cli", "Gemini CLI", "json", "mcpServers",
            "httpUrl", (".gemini", "settings.json"),
        ),
        Target(
            "cursor", "Cursor", "json", "mcpServers",
            "url", (".cursor", "mcp.json"),
        ),
        Target(
            "vscode", "VS Code", "json", "servers",
            "type_http", ("Code", "User", "mcp.json"), use_config_dir=True,
        ),
        Target(
            "claude-desktop", "Claude Desktop", "json", "mcpServers",
            None, ("Claude", "claude_desktop_config.json"), use_config_dir=True,
        ),
        Target(
            "windsurf", "Windsurf", "json", "mcpServers",
            "serverUrl", (".codeium", "windsurf", "mcp_config.json"),
        ),
        Target(
            "zed", "Zed", "json", "context_servers",
            "url", ("zed", "settings.json"), use_config_dir=True,
        ),
    ]
}


def resolve_home(home: str | Path | None = None) -> Path:
    if home:
        return Path(home).expanduser()
    env = os.environ.get(ENV_HOME)
    if env:
        return Path(env).expanduser()
    return Path.home()


def master_path(home: Path, override: str | Path | None = None) -> Path:
    if override:
        return Path(override).expanduser()
    env = os.environ.get(ENV_CONFIG)
    if env:
        return Path(env).expanduser()
    return home / ".config" / APP_NAME / "servers.json"


def target_path(target: Target, home: Path) -> Path:
    env = os.environ.get(target.env_var)
    if env:
        return Path(env).expanduser()
    if not target.use_config_dir:
        return home.joinpath(*target.rel_parts)

    # Overridden homes always use the Linux layout, ignoring host directories.
    base = home / ".config"
    parts = target.rel_parts
    if os.environ.get(ENV_HOME) or home != Path.home():
        return base.joinpath(*parts)
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else home / "AppData" / "Roaming"
        if target.name == "zed":
            parts = ("Zed", "settings.json")
    elif sys.platform == "darwin":
        if target.name != "zed":
            base = home / "Library" / "Application Support"
    elif target.name == "zed":
        xdg = Path(os.environ.get("XDG_CONFIG_HOME", ""))
        if xdg.is_absolute():
            base = xdg
    return base.joinpath(*parts)


# ---------------------------------------------------------------- master

def validate_server(name: str, entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise ConfigError(f"server {name!r}: entry must be an object")
    has_command = "command" in entry
    has_url = "url" in entry
    if has_command == has_url:
        raise ConfigError(
            f"server {name!r}: set exactly one of 'command' (stdio) "
            f"or 'url' (remote)"
        )
    if has_command and not isinstance(entry["command"], str):
        raise ConfigError(f"server {name!r}: 'command' must be a string")
    if has_url and not isinstance(entry["url"], str):
        raise ConfigError(f"server {name!r}: 'url' must be a string")
    args = entry.get("args", [])
    if not isinstance(args, list) or not all(
        isinstance(a, str) for a in args
    ):
        raise ConfigError(f"server {name!r}: 'args' must be a list of strings")
    for field_name in ("env", "headers"):
        value = entry.get(field_name, {})
        if not isinstance(value, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in value.items()
        ):
            raise ConfigError(
                f"server {name!r}: {field_name!r} must map strings to strings"
            )
    return entry


def load_master(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        raise ConfigError(
            f"master config not found: {path}\n"
            f"Run `{APP_NAME} init` to create one, or "
            f"`{APP_NAME} import --from <target>` to build it from an "
            f"existing tool config."
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"master config {path} is not valid JSON: {exc}")
    if not isinstance(data, dict) or not isinstance(
        data.get("servers"), dict
    ):
        raise ConfigError(
            f"master config {path} must look like "
            f'{{"servers": {{"<name>": {{...}}}}}}'
        )
    return {
        name: validate_server(name, entry)
        for name, entry in data["servers"].items()
    }


def save_master(path: Path, servers: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"servers": servers}, indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")


EXAMPLE_SERVERS: dict[str, dict[str, Any]] = {
    "filesystem": {
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/allow"],
    },
    "markitdown": {
        "command": "uvx",
        "args": ["markitdown-mcp"],
    },
    "example-remote": {
        "url": "https://example.com/mcp",
        "headers": {"Authorization": "Bearer REPLACE_ME"},
    },
}


# ------------------------------------------------------------- conversion

def to_target_entry(target: Target, entry: dict[str, Any]) -> dict[str, Any]:
    """Convert a master entry into a target tool's native entry shape."""
    extras = {k: v for k, v in entry.items() if k not in MANAGED_KEYS}
    out: dict[str, Any] = {}
    if "url" in entry:
        style = target.remote_style
        if style is None:
            raise UnsupportedRemote(f"{target.label} config only supports stdio")
        if style == "type_http":
            out["type"] = "http"
            out["url"] = entry["url"]
        elif style == "serverUrl":
            out["serverUrl"] = entry["url"]
        elif style == "httpUrl":
            out["httpUrl"] = entry["url"]
        else:  # "url" and "toml_url"
            out["url"] = entry["url"]
        if entry.get("headers"):
            key = "http_headers" if target.fmt == "toml" else "headers"
            out[key] = dict(entry["headers"])
    else:
        if target.name == "vscode":
            out["type"] = "stdio"
        out["command"] = entry["command"]
        if entry.get("args"):
            out["args"] = list(entry["args"])
        if entry.get("env"):
            out["env"] = dict(entry["env"])
    out.update(extras)
    return out


def from_target_entry(target: Target, entry: Any) -> dict[str, Any]:
    """Convert a target tool's native entry back into master shape."""
    if not isinstance(entry, dict):
        raise ConfigError("server entry is not an object")
    out: dict[str, Any] = {}
    url = None
    for key in ("url", "httpUrl", "serverUrl"):
        if isinstance(entry.get(key), str):
            url = entry[key]
            break
    if url is not None and "command" not in entry:
        if target.remote_style is None:
            raise UnsupportedRemote(f"{target.label} config only supports stdio")
        out["url"] = url
        headers = entry.get("headers") or entry.get("http_headers")
        if isinstance(headers, dict) and headers:
            out["headers"] = {str(k): str(v) for k, v in headers.items()}
    elif isinstance(entry.get("command"), str):
        out["command"] = entry["command"]
        if entry.get("args"):
            out["args"] = [str(a) for a in entry["args"]]
        if isinstance(entry.get("env"), dict) and entry["env"]:
            out["env"] = {str(k): str(v) for k, v in entry["env"].items()}
    else:
        raise ConfigError(
            "entry has neither 'command' nor a remote url field"
        )
    for key, value in entry.items():
        if key not in MANAGED_KEYS:
            out[key] = value
    return out


def entries_match(converted: dict[str, Any], existing: Any) -> bool:
    """True if existing entry already carries the managed fields."""
    if not isinstance(existing, dict):
        return False
    for key, value in converted.items():
        if existing.get(key) != value:
            return False
    stale = (MANAGED_KEYS & set(existing)) - set(converted)
    return not stale


def merge_entry(
    converted: dict[str, Any], existing: Any
) -> dict[str, Any]:
    """Converted entry, preserving unmanaged fields the user added."""
    merged: dict[str, Any] = {}
    if isinstance(existing, dict):
        for key, value in existing.items():
            if key not in MANAGED_KEYS:
                merged[key] = value
    # Managed fields first for readability, extras after.
    result = dict(converted)
    for key, value in merged.items():
        result.setdefault(key, value)
    return result


# ------------------------------------------------------------ target IO

def _parse_json_target(target: Target, text: str) -> tuple[dict[str, Any], str]:
    """Return the document and the JSON used to locate fields in the source."""
    if not text.strip():
        return {}, ""
    source = jsonc.mask_jsonc(text) if target.name == "zed" else text
    try:
        doc = json.loads(source)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"invalid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise ConfigError("top level is not a JSON object")
    if not isinstance(doc.get(target.key, {}), dict):
        raise ConfigError(f"{target.key!r} is not an object")
    return doc, source


def read_target(
    target: Target, path: Path
) -> tuple[bool, dict[str, Any], str | None]:
    """Return (exists, raw servers dict, error message)."""
    if not path.exists():
        return False, {}, None
    text = path.read_text(encoding="utf-8")
    if target.fmt == "json":
        try:
            doc, _ = _parse_json_target(target, text)
        except ConfigError as exc:
            return True, {}, str(exc)
        return True, doc.get(target.key, {}), None
    # TOML
    if tomllib is None:
        return True, {}, "reading TOML needs Python 3.11+ (tomllib)"
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return True, {}, f"invalid TOML: {exc}"
    servers = doc.get(target.key, {})
    if not isinstance(servers, dict):
        return True, {}, f"[{target.key}] is not a table"
    return True, servers, None


def backup_file(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"{path.name}.bak-{stamp}")
    counter = 1
    while backup.exists():
        backup = path.with_name(f"{path.name}.bak-{stamp}-{counter}")
        counter += 1
    shutil.copy2(path, backup)
    return backup


@dataclass
class Plan:
    target: Target
    path: Path
    exists: bool
    error: str | None = None
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    kept_extra: list[str] = field(default_factory=list)
    skipped_remote: list[str] = field(default_factory=list)
    new_text: str | None = None  # None means "no write needed"

    @property
    def changed(self) -> bool:
        return self.new_text is not None

    def summary(self) -> str:
        if self.error:
            return f"ERROR: {self.error}"
        parts = []
        if self.added:
            parts.append("add " + ", ".join(self.added))
        if self.updated:
            parts.append("update " + ", ".join(self.updated))
        if self.removed:
            parts.append("remove " + ", ".join(self.removed))
        if not parts:
            base = "already in sync" if self.exists else "nothing to do"
        else:
            base = "; ".join(parts)
            if not self.exists:
                base += " (create file)"
        if self.kept_extra:
            base += f"; keep extra: {', '.join(self.kept_extra)}"
        return base


def _plan_json(
    target: Target,
    path: Path,
    servers: dict[str, dict[str, Any]],
    prune: bool,
) -> Plan:
    plan = Plan(target, path, path.exists())
    text = path.read_text(encoding="utf-8") if plan.exists else ""
    try:
        doc, source = _parse_json_target(target, text)
    except ConfigError as exc:
        plan.error = str(exc)
        return plan
    existing = doc.get(target.key, {})
    merged: dict[str, Any] = {}
    for name, raw in existing.items():
        if name in servers:
            continue
        if prune:
            plan.removed.append(name)
        else:
            merged[name] = raw
            plan.kept_extra.append(name)
    for name, entry in servers.items():
        try:
            converted = to_target_entry(target, entry)
        except UnsupportedRemote:
            plan.skipped_remote.append(name)
            # A same-name local entry is still in the master, even under --prune.
            if name in existing:
                merged[name] = existing[name]
            continue
        if name not in existing:
            plan.added.append(name)
            merged[name] = converted
        elif entries_match(converted, existing[name]):
            merged[name] = existing[name]
        else:
            plan.updated.append(name)
            merged[name] = merge_entry(converted, existing[name])
    if (plan.exists or plan.skipped_remote) and not (
        plan.added or plan.updated or plan.removed
    ):
        return plan  # unchanged: do not rewrite / reformat
    if target.name == "zed" and source:
        plan.new_text = jsonc.replace_object(text, source, target.key, merged)
    else:
        doc[target.key] = merged
        plan.new_text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    return plan


# ------------------------------------------------------------------ TOML

_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
_HEADER = re.compile(r"^\s*(\[\[?)([^\]]+)\]\]?\s*(?:#.*)?$")


def _toml_key(name: str) -> str:
    return name if _BARE_KEY.match(name) else json.dumps(name, ensure_ascii=False)


def _toml_value(value: Any) -> str | None:
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list) and all(
        isinstance(v, (str, int, float, bool)) for v in value
    ):
        return "[" + ", ".join(_toml_value(v) or '""' for v in value) + "]"
    return None


def _render_toml_server(name: str, entry: dict[str, Any]) -> str:
    lines = [f"[mcp_servers.{_toml_key(name)}]"]
    subtables: list[tuple[str, dict[str, Any]]] = []
    for key, value in entry.items():
        if isinstance(value, dict):
            subtables.append((key, value))
            continue
        rendered = _toml_value(value)
        if rendered is not None:
            lines.append(f"{_toml_key(key)} = {rendered}")
    for key, table in subtables:
        lines.append("")
        lines.append(f"[mcp_servers.{_toml_key(name)}.{_toml_key(key)}]")
        for sub_key, sub_value in table.items():
            rendered = _toml_value(sub_value)
            if rendered is not None:
                lines.append(f"{_toml_key(sub_key)} = {rendered}")
    return "\n".join(lines) + "\n"


def _split_toml_blocks(text: str) -> list[tuple[list[str] | None, str]]:
    """Split TOML text into (header path or None for preamble, raw text)."""
    blocks: list[tuple[list[str] | None, list[str]]] = [(None, [])]
    for line in text.splitlines(keepends=True):
        match = _HEADER.match(line.rstrip("\n"))
        if match:
            raw_path = match.group(2).strip()
            path = []
            for part in raw_path.split("."):
                part = part.strip()
                if len(part) >= 2 and part[0] in "\"'" and part[-1] == part[0]:
                    part = part[1:-1]
                path.append(part)
            blocks.append((path, [line]))
        else:
            blocks[-1][1].append(line)
    return [(path, "".join(lines)) for path, lines in blocks]


def _strip_preamble_mcp(preamble: str) -> str:
    """Remove top-level mcp_servers assignments from the preamble.

    Handles single-line forms like ``mcp_servers = {...}`` or
    ``mcp_servers.foo.command = "x"``. Multi-line inline tables raise.
    """
    out_lines = []
    for line in preamble.splitlines(keepends=True):
        stripped = line.strip()
        if re.match(r"^mcp_servers(\s|=|\.)", stripped):
            if stripped.count("{") != stripped.count("}"):
                raise ConfigError(
                    "config.toml defines mcp_servers as a multi-line "
                    "inline table; convert it to [mcp_servers.<name>] "
                    "sections first, then re-run sync"
                )
            continue
        out_lines.append(line)
    return "".join(out_lines)


def _plan_toml(
    target: Target,
    path: Path,
    servers: dict[str, dict[str, Any]],
    prune: bool,
) -> Plan:
    exists, existing, error = read_target(target, path)
    plan = Plan(target, path, exists, error)
    if error:
        return plan
    converted = {
        name: to_target_entry(target, entry)
        for name, entry in servers.items()
    }
    for name in existing:
        if name not in servers:
            if prune:
                plan.removed.append(name)
            else:
                plan.kept_extra.append(name)
    for name in servers:
        if name not in existing:
            plan.added.append(name)
        elif not entries_match(converted[name], existing[name]):
            plan.updated.append(name)
    if exists and not (plan.added or plan.updated or plan.removed):
        return plan
    old_text = path.read_text(encoding="utf-8") if exists else ""
    try:
        blocks = _split_toml_blocks(old_text)
        kept: list[str] = []
        for header_path, raw in blocks:
            if header_path is None:
                kept.append(_strip_preamble_mcp(raw))
            elif header_path and header_path[0] == "mcp_servers":
                owner = header_path[1] if len(header_path) > 1 else None
                if owner is None:
                    continue  # bare [mcp_servers] header: regenerated implicitly
                if owner in servers or prune:
                    continue  # replaced below / pruned
                kept.append(raw)  # user's own server: verbatim
            else:
                kept.append(raw)
    except ConfigError as exc:
        plan.error = str(exc)
        plan.new_text = None
        return plan
    body = "".join(kept).rstrip("\n")
    rendered = [
        _render_toml_server(
            name, merge_entry(converted[name], existing.get(name))
        )
        for name in servers
    ]
    sections = "\n".join(rendered)
    if body and sections:
        plan.new_text = body + "\n\n" + sections
    elif sections:
        plan.new_text = sections
    else:
        plan.new_text = body + ("\n" if body else "")
    return plan


def plan_sync(
    target: Target,
    path: Path,
    servers: dict[str, dict[str, Any]],
    prune: bool = False,
) -> Plan:
    if target.fmt == "toml":
        return _plan_toml(target, path, servers, prune)
    return _plan_json(target, path, servers, prune)


def apply_plan(plan: Plan) -> Path | None:
    """Write the planned content, backing up first. Returns backup path."""
    if plan.error or plan.new_text is None:
        return None
    plan.path.parent.mkdir(parents=True, exist_ok=True)
    backup = backup_file(plan.path) if plan.path.exists() else None
    plan.path.write_text(plan.new_text, encoding="utf-8")
    return backup


# ---------------------------------------------------------------- doctor

@dataclass
class DoctorRow:
    target: Target
    path: Path
    exists: bool
    status: str  # ok | drift | missing | error
    detail: str
    skipped_remote: list[str] = field(default_factory=list)


def doctor_target(
    target: Target, path: Path, servers: dict[str, dict[str, Any]]
) -> DoctorRow:
    exists, existing, error = read_target(target, path)
    if error:
        return DoctorRow(target, path, True, "error", error)
    missing, differing, skipped = [], [], []
    for name, entry in servers.items():
        try:
            converted = to_target_entry(target, entry)
        except UnsupportedRemote:
            skipped.append(name)
            continue
        if name not in existing:
            missing.append(name)
        elif not entries_match(converted, existing[name]):
            differing.append(name)
    if not exists and (missing or not skipped):
        return DoctorRow(target, path, False, "missing", "file does not exist", skipped)
    extra = [n for n in existing if n not in servers]
    if missing or differing:
        parts = []
        if missing:
            parts.append("missing: " + ", ".join(missing))
        if differing:
            parts.append("differs: " + ", ".join(differing))
        if extra:
            parts.append(f"extra kept: {', '.join(extra)}")
        return DoctorRow(target, path, True, "drift", "; ".join(parts), skipped)
    detail = f"{len(servers) - len(skipped)} server(s) in sync"
    if extra:
        detail += f"; extra kept: {', '.join(extra)}"
    return DoctorRow(target, path, exists, "ok", detail, skipped)
