# Contributing

Thanks for your interest in mcp-confsync!

## Development setup

```bash
git clone <this repo>
cd mcp-confsync
pip install -e .
python -m unittest discover -s tests -v
```

The project uses only the Python standard library; please keep it
that way unless there is a strong reason not to.

## Adding a new target tool

1. Add a `Target` entry in `src/mcp_confsync/core.py` (config path,
   servers key, remote-server field style).
2. If the tool expresses remote servers in a new way, add a
   `remote_style` and handle it in `to_target_entry` /
   `from_target_entry`.
3. Add tests in `tests/test_mcp_confsync.py` covering the new
   target's format. Tests must run inside temporary directories —
   never read or write real tool configs.
4. Update the supported-tools table in `README.md` and
   `README.zh-CN.md`, and add a CHANGELOG entry.

## Reporting bugs

Please include your OS, Python version, the command you ran, and the
relevant (secret-free!) config snippets. Never paste real tokens from
`env` or `headers` into an issue.
