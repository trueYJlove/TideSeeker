"""Dependencies shared by local API routes."""

from __future__ import annotations

from dataclasses import dataclass

from quant_engine.api.jobs import JobManager
from quant_engine.config import WorkspaceConfig
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import WorkspaceRepository


@dataclass(slots=True)
class AppContext:
    config: WorkspaceConfig
    store: ParquetStore
    repository: WorkspaceRepository
    jobs: JobManager

    @classmethod
    def create(cls, config: WorkspaceConfig) -> AppContext:
        store = ParquetStore(config.data_dir)
        repository = WorkspaceRepository(config.database_path)
        return cls(config, store, repository, JobManager(config, store, repository))
