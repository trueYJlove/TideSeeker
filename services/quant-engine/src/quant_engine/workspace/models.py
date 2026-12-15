"""Stable native workspace transfer contracts."""

from pydantic import BaseModel, ConfigDict, Field


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class WorkspaceBackupPreview(Closed):
    file_name: str
    preview_token: str
    created_at: str
    format_version: int
    database_version: int
    start_date: str | None
    end_date: str | None
    file_count: int
    size_bytes: int
    strategies: int
    backtests: int
    journal_trades: int


class WorkspaceRestored(Closed):
    folder_name: str


class PreviewConfirmation(Closed):
    preview_token: str = Field(pattern="^[a-f0-9]{64}$")


class BackupPath(Closed):
    file: str = Field(min_length=1, max_length=2048)


class RestoreRequest(BackupPath, PreviewConfirmation):
    parent: str = Field(min_length=1, max_length=2048)
