"""Command line interface for mcp-confsync."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .core import (
    APP_NAME,
    EXAMPLE_SERVERS,
    TARGETS,
    ConfigError,
    Target,
    UnsupportedRemote,
    apply_plan,
    backup_file,
    doctor_target,
    from_target_entry,
    load_master,
    master_path,
    plan_sync,
    read_target,
    resolve_home,
    save_master,
    target_path,
    validate_server,
)

TARGET_WIDTH = max(len(name) for name in TARGETS)


def _selected_targets(names: list[str] | None):
    if not names:
        return list(TARGETS.values())
    return [TARGETS[name] for name in names]


def _write_master(config: Path, servers: dict) -> None:
    if config.exists():
        print(f"backup: {backup_file(config)}")
    save_master(config, servers)


def cmd_init(args: argparse.Namespace, home: Path, config: Path) -> int:
    if config.exists() and not args.force:
        print(f"master config already exists: {config}")
        print("Use --force to overwrite it (a backup is made first).")
        return 1
    _write_master(config, EXAMPLE_SERVERS)
    print(f"created {config}")
    print("Edit it to describe your MCP servers, then run:")
    print(f"  {APP_NAME} sync --dry-run   # preview")
    print(f"  {APP_NAME} sync             # apply")
    print(
        "Note: env/headers may contain secrets. "
        "Do not commit this file to git."
    )
    return 0


def _parse_pairs(option: str, pairs: list[str]) -> dict[str, str]:
    result = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key.strip():
            # Never include a potentially secret value in the error.
            raise ConfigError(f"{option} expects KEY=VALUE with a nonempty key")
        result[key] = value
    return result


def cmd_add(args: argparse.Namespace, home: Path, config: Path) -> int:
    entry = {}
    if args.server_command is not None:
        entry["command"] = args.server_command
    if args.url is not None:
        entry["url"] = args.url
    if args.arg:
        entry["args"] = args.arg
    if args.env:
        entry["env"] = _parse_pairs("--env", args.env)
    if args.header:
        entry["headers"] = _parse_pairs("--header", args.header)
    validate_server(args.name, entry)
    if args.url is not None and (args.arg or args.env):
        raise ConfigError("--arg and --env require --command")
    if args.server_command is not None and args.header:
        raise ConfigError("--header requires --url")

    servers = load_master(config) if config.exists() else {}
    exists = args.name in servers
    if exists and not args.force:
        print(f"server {args.name!r} already exists in {config}. "
              "Use --force to replace it.", file=sys.stderr)
        return 1
    servers[args.name] = entry
    _write_master(config, servers)
    print(f"{'updated' if exists else 'added'} {args.name} in {config}")
    return 0


def cmd_remove(args: argparse.Namespace, home: Path, config: Path) -> int:
    servers = load_master(config)
    if args.name not in servers:
        print(f"server {args.name!r} not found in {config}", file=sys.stderr)
        return 1
    del servers[args.name]
    _write_master(config, servers)
    print(f"removed {args.name} from {config}")
    return 0


def cmd_list(args: argparse.Namespace, home: Path, config: Path) -> int:
    servers = load_master(config)
    if not servers:
        print(f"no servers in {config}")
        return 0
    width = max(len(name) for name in servers)
    for name, entry in servers.items():
        if "url" in entry:
            kind, detail = "remote", entry["url"]
        else:
            kind = "stdio"
            detail = " ".join([entry["command"], *entry.get("args", [])])
        print(f"{name:<{width}}  {kind:<6}  {detail}")
    return 0


def _warn_skipped_remote(target: Target, names: list[str]) -> None:
    if names:
        print(f"warning: {target.label} config only supports stdio. "
              f"Skipped remote servers: {', '.join(names)}", file=sys.stderr)


def cmd_sync(args: argparse.Namespace, home: Path, config: Path) -> int:
    servers = load_master(config)
    failures = 0
    for target in _selected_targets(args.target):
        path = target_path(target, home)
        plan = plan_sync(target, path, servers, prune=args.prune)
        _warn_skipped_remote(target, plan.skipped_remote)
        print(f"{target.name:<{TARGET_WIDTH}} {path}")
        print(f"{'':<{TARGET_WIDTH}} {plan.summary()}")
        if plan.error:
            failures += 1
            continue
        if args.dry_run:
            if plan.changed:
                print(f"{'':<{TARGET_WIDTH}} (dry-run: nothing written)")
            continue
        backup = apply_plan(plan)
        if backup:
            print(f"{'':<{TARGET_WIDTH}} backup: {backup}")
    return 1 if failures else 0


def cmd_doctor(args: argparse.Namespace, home: Path, config: Path) -> int:
    servers = load_master(config)
    rows = [
        doctor_target(target, target_path(target, home), servers)
        for target in _selected_targets(args.target)
    ]
    print(f"master: {config} ({len(servers)} server(s))")
    print(f"{'target':<{TARGET_WIDTH}} {'exists':<6} {'status':<8} detail")
    print(f"{'-' * TARGET_WIDTH} {'-' * 6} {'-' * 8} {'-' * 40}")
    problems = 0
    for row in rows:
        _warn_skipped_remote(row.target, row.skipped_remote)
        if row.status != "ok":
            problems += 1
        print(
            f"{row.target.name:<{TARGET_WIDTH}} "
            f"{'yes' if row.exists else 'no':<6} "
            f"{row.status:<8} {row.detail}"
        )
        print(f"{'':<{TARGET_WIDTH}} {row.path}")
    if problems:
        print(f"\n{problems} target(s) need attention. "
              f"Run `{APP_NAME} sync` to fix drift/missing files.")
        return 1
    print("\nall targets in sync")
    return 0


def cmd_import(args: argparse.Namespace, home: Path, config: Path) -> int:
    target = TARGETS[args.from_target]
    path = target_path(target, home)
    exists, existing, error = read_target(target, path)
    if not exists:
        print(f"{target.label} config not found: {path}")
        return 1
    if error:
        print(f"cannot import from {path}: {error}")
        return 1
    if not existing:
        print(f"no MCP servers found in {path}")
        return 1
    servers: dict = {}
    if config.exists():
        servers = load_master(config)
    added, updated, skipped, failed = [], [], [], []
    skipped_remote = []
    for name, raw in existing.items():
        try:
            entry = from_target_entry(target, raw)
        except UnsupportedRemote:
            skipped_remote.append(name)
            continue
        except ConfigError as exc:
            failed.append(f"{name} ({exc})")
            continue
        if name not in servers:
            servers[name] = entry
            added.append(name)
        elif args.force:
            servers[name] = entry
            updated.append(name)
        else:
            skipped.append(name)
    _warn_skipped_remote(target, skipped_remote)
    if len(skipped_remote) == len(existing):
        print(f"No supported servers to import from {path}. Master unchanged.")
        return 0
    if added or updated:
        _write_master(config, servers)
    print(f"imported from {target.name} ({path}) into {config}")
    if added:
        print("  added:   " + ", ".join(added))
    if updated:
        print("  updated: " + ", ".join(updated))
    if skipped:
        print("  skipped (already in master, use --force): "
              + ", ".join(skipped))
    if failed:
        print("  failed:  " + ", ".join(failed))
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description=(
            "Keep MCP server configs in sync across AI coding tools "
            f"({', '.join(t.label for t in TARGETS.values())}) "
            "from one master file."
        ),
    )
    parser.add_argument("--version", action="version",
                        version=f"{APP_NAME} {__version__}")
    parser.add_argument(
        "--config", metavar="PATH",
        help="master config path (default: ~/.config/mcp-confsync/"
             "servers.json, or $MCP_CONFSYNC_CONFIG)",
    )
    parser.add_argument(
        "--home", metavar="DIR",
        help="home directory to resolve tool configs under "
             "(default: $MCP_CONFSYNC_HOME or your real home)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="create an example master config")
    p_init.add_argument("--force", action="store_true",
                        help="overwrite an existing master config (backed up)")
    p_init.set_defaults(func=cmd_init)

    p_add = sub.add_parser(
        "add", help="add a stdio or remote server to the master config")
    p_add.add_argument("name", help="server name")
    p_add.add_argument("--command", dest="server_command", metavar="CMD",
                       help="stdio command (choose either --command or --url)")
    p_add.add_argument("--arg", action="append", metavar="A",
                       help="stdio argument (repeatable, use --arg=-y for flags)")
    p_add.add_argument("--env", action="append", metavar="K=V",
                       help="stdio environment variable (repeatable)")
    p_add.add_argument("--url", help="remote server URL")
    p_add.add_argument("--header", action="append", metavar="K=V",
                       help="remote HTTP header (repeatable)")
    p_add.add_argument("--force", action="store_true",
                       help="replace an existing server with the same name")
    p_add.set_defaults(func=cmd_add)

    p_remove = sub.add_parser(
        "remove", help="remove a server from the master config")
    p_remove.add_argument("name", help="server name")
    p_remove.set_defaults(func=cmd_remove)

    p_list = sub.add_parser("list", help="list servers in the master config")
    p_list.set_defaults(func=cmd_list)

    p_sync = sub.add_parser(
        "sync", help="sync the master config into each tool's config")
    p_sync.add_argument("--dry-run", action="store_true",
                        help="show what would change, write nothing")
    p_sync.add_argument("--target", action="append", choices=list(TARGETS),
                        metavar="NAME",
                        help="only sync this target (repeatable)")
    p_sync.add_argument("--prune", action="store_true",
                        help="also remove servers that are in a target "
                             "but not in the master config")
    p_sync.set_defaults(func=cmd_sync)

    p_doctor = sub.add_parser(
        "doctor", help="check each target against the master config")
    p_doctor.add_argument("--target", action="append", choices=list(TARGETS),
                          metavar="NAME",
                          help="only check this target (repeatable)")
    p_doctor.set_defaults(func=cmd_doctor)

    p_import = sub.add_parser(
        "import", help="import servers from an existing tool config")
    p_import.add_argument("--from", dest="from_target", required=True,
                          choices=list(TARGETS), metavar="NAME",
                          help="target to import from")
    p_import.add_argument("--force", action="store_true",
                          help="overwrite master entries with the same name")
    p_import.set_defaults(func=cmd_import)
    return parser


def _normalize_server_args(argv: list[str]) -> list[str]:
    # Accept "--arg -y" as "--arg=-y" for commands such as npx.
    normalized = []
    for token in argv:
        if (normalized and normalized[-1] == "--arg"
                and token.startswith("-") and not token.startswith("--")):
            normalized[-1] = f"--arg={token}"
        else:
            normalized.append(token)
    return normalized


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args, extra = parser.parse_known_args(
        _normalize_server_args(sys.argv[1:] if argv is None else argv)
    )
    if extra:
        if args.command in ("add", "remove"):
            # Unquoted env/header values can spill into extra arguments.
            parser.error(f"unexpected arguments to {args.command}. "
                         "Quote values with spaces.")
        parser.error("unrecognized arguments: " + " ".join(extra))
    home = resolve_home(args.home)
    config = master_path(home, args.config)
    try:
        return args.func(args, home, config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
