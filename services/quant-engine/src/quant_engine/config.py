"""User workspace paths and configuration."""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from stat import S_IMODE
from tempfile import TemporaryDirectory
from threading import Lock
from typing import cast

_WORKSPACE_INIT_LOCK = Lock()


@dataclass(frozen=True)
class WorkspaceConfig:
    root: Path
    settings: dict[str, object]
    tushare_token: str | None = field(repr=False)

    @property
    def database_path(self) -> Path:
        return self.root / "workspace.db"

    @property
    def data_dir(self) -> Path:
        return self.root / "data"


def workspace_dir() -> Path:
    """Return the configured workspace or the default under the user's home."""
    configured = os.environ.get("QUANT_WORKSPACE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path.home() / ".a-share-quant-workbench"


def initialize_workspace() -> WorkspaceConfig:
    """Create missing workspace directories and load the user's settings."""
    root = workspace_dir()
    with _WORKSPACE_INIT_LOCK:
        return _initialize_workspace(root)


def _initialize_workspace(root: Path) -> WorkspaceConfig:
    for relative in (
        "logs",
        "data/.staging",
        "data/market/daily_bars",
        "data/market/index_daily",
        "data/reference",
        "data/fundamental",
        "data/events",
        "data/derived",
        "strategies",
        "plugins",
        "backtest_artifacts",
    ):
        (root / relative).mkdir(parents=True, exist_ok=True)

    path = root / "config.json"
    if not path.exists():
        with TemporaryDirectory(dir=root) as directory:
            staged = Path(directory) / path.name
            descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write("{}\n")

            try:
                # Publish atomically and preserve any existing settings.
                if os.name == "nt":
                    staged.rename(path)
                else:
                    path.hardlink_to(staged)
            except FileExistsError:
                pass

    if os.name != "nt" and S_IMODE(path.stat().st_mode) != 0o600:
        raise PermissionError(f"Expected permissions 0600 for {path}")

    with path.open(encoding="utf-8") as stream:
        settings = json.load(stream)
    if not isinstance(settings, dict):
        raise ValueError(f"Expected a JSON object in {path}")

    token = (os.environ.get("TUSHARE_TOKEN") or "").strip() or None
    return WorkspaceConfig(
        root,
        cast(dict[str, object], settings),
        token,
    )
