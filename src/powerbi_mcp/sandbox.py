"""Filesystem sandbox: only allow reads/writes under configured roots.

Env (semicolon-separated paths):
    MCP_POWERBI_ALLOWED_READ_ROOTS   default  the working directory
    MCP_POWERBI_ALLOWED_WRITE_ROOTS  default  the working directory
"""

import os
from pathlib import Path

# Default sandbox: the working directory the server was started from, so a
# locally spawned server can read/write the files a client asks about without
# extra config. Set the two env vars to narrow this down.
DEFAULT_READ_ROOTS = str(Path.cwd())
DEFAULT_WRITE_ROOTS = str(Path.cwd())


def _roots(env_var: str, default: str) -> list[Path]:
    raw = os.environ.get(env_var, default)
    return [Path(p).resolve() for p in raw.split(";") if p.strip()]


def _under(path: Path, roots: list[Path]) -> bool:
    for root in roots:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def check_read(raw: str) -> Path:
    """Resolve a path and refuse if it is outside the allowed read roots."""
    p = Path(raw).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"not found: {p}")
    if not _under(p, _roots("MCP_POWERBI_ALLOWED_READ_ROOTS", DEFAULT_READ_ROOTS)):
        raise PermissionError(f"outside allowed read roots: {p}")
    return p


def check_write(raw: str, must_exist: bool = False) -> Path:
    """Resolve a path and refuse if it is outside the allowed write roots."""
    p = Path(raw).expanduser().resolve()
    if must_exist and not p.exists():
        raise FileNotFoundError(f"not found: {p}")
    if not _under(p, _roots("MCP_POWERBI_ALLOWED_WRITE_ROOTS", DEFAULT_WRITE_ROOTS)):
        raise PermissionError(f"outside allowed write roots: {p}")
    return p
