"""JSON command-line entry points for the local research workflows."""

import argparse
import json
import re
import sqlite3
import sys
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import cast
from uuid import UUID

import polars as pl

from quant_engine.api.errors import ApiError
from quant_engine.api.strategy_service import load_strategy
from quant_engine.backtest.portfolio import (
    PortfolioSettings,
    default_portfolio_settings,
)
from quant_engine.backtest.run import run_backtest
from quant_engine.config import WorkspaceConfig, initialize_workspace
from quant_engine.data.base import (
    DEFAULT_ETF_SYNC_CODES,
    BaseDataProvider,
    DateRange,
    ProviderError,
)
from quant_engine.data.etf_sync import sync_etf_bars
from quant_engine.data.etl import IncrementalETL
from quant_engine.data.financial_sync import sync_akshare_financials
from quant_engine.data.generations import generation_access, prune_generations
from quant_engine.data.industry_history import diagnose_industry_coverage
from quant_engine.data.industry_sync import sync_industry_history
from quant_engine.data.providers.akshare import AKShareIndexProvider
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.providers.local_parquet import LocalParquetProvider
from quant_engine.data.providers.tushare_pro import TushareProProvider
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.db.sqlite import initialize_database
from quant_engine.factors.base import FACTOR_ID_PATTERN
from quant_engine.factors.registry import FactorRegistry
from quant_engine.regime.classifier import (
    MarketRegime,
    refresh_market_regime,
)
from quant_engine.strategy.router import StrategyRouter
from quant_engine.strategy.schema import (
    BUILTIN_STRATEGIES,
    StrategyConfig,
    parse_strategy,
)

_DEFAULT_STRATEGY = "a_share_mf_focus_v3"
_Command = Callable[
    [argparse.Namespace, WorkspaceConfig, WorkspaceRepository],
    tuple[int, dict[str, object]],
]


def _day(text: str) -> date:
    try:
        parsed = date.fromisoformat(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Use a trading date in YYYY-MM-DD format"
        ) from error
    if parsed.isoformat() != text:
        raise argparse.ArgumentTypeError("Use a trading date in YYYY-MM-DD format")
    return parsed


def _provider(args: argparse.Namespace, config: WorkspaceConfig) -> BaseDataProvider:
    if args.disclosures is not None and args.provider != "baostock":
        raise ValueError("--disclosures applies to the baostock provider")
    if args.provider == "local_parquet":
        if args.source_dir is None:
            raise ValueError("--source-dir is required with --provider local_parquet")
        return LocalParquetProvider(args.source_dir)
    if args.source_dir is not None:
        raise ValueError("--source-dir applies to the local_parquet provider")
    if args.provider == "tushare_pro":
        if not config.tushare_token:
            raise ValueError("Set TUSHARE_TOKEN before using the tushare_pro provider")
        return TushareProProvider(config.tushare_token)
    if args.provider == "akshare":
        return AKShareIndexProvider()
    return BaoStockProvider(disclosures=args.disclosures)


def _sync(
    args: argparse.Namespace,
    config: WorkspaceConfig,
    repository: WorkspaceRepository,
) -> tuple[int, dict[str, object]]:
    source = _provider(args, config)
    result = IncrementalETL(config).sync(
        DateRange(args.start, args.end),
        source,
        run_id=str(args.run_id) if args.run_id else None,
    )
    return (0 if result.status == "DONE" else 1), {
        "status": result.status,
        "run_id": result.run_id,
        "run": repository.sync_run(result.run_id),
        "failures": [
            {"scope": part.scope, "key": part.key, "message": message}
            for part, message in result.failures
        ],
    }


def _regime(
    args: argparse.Namespace,
    config: WorkspaceConfig,
    repository: WorkspaceRepository,
) -> tuple[int, dict[str, object]]:
    store = ParquetStore(config.data_dir)
    refresh_market_regime(store)
    daily = store.read("market_regime_daily")
    if args.date is not None:
        daily = daily.filter(pl.col("trade_date") == args.date)
    regime = daily.row(-1, named=True) if not daily.is_empty() else None
    return 0, {"regime": regime}


def _strategy(
    args: argparse.Namespace,
    config: WorkspaceConfig,
    repository: WorkspaceRepository,
) -> tuple[FactorRegistry, StrategyConfig, str, bool, int]:
    registry = FactorRegistry()
    if len(args.plugin) != len(args.trust_plugin_sha256):
        raise ValueError(
            "Each --plugin requires its reviewed --trust-plugin-sha256 digest"
        )
    for plugin, digest in zip(args.plugin, args.trust_plugin_sha256, strict=True):
        registry.load_plugin(plugin, expected_sha256=digest.lower())
    if re.fullmatch(FACTOR_ID_PATTERN, args.strategy):
        try:
            loaded = load_strategy(
                args.strategy, config.root, repository, registry=registry
            )
        except ApiError as error:
            raise ValueError(error.message) from error
        return (
            registry,
            loaded.config,
            loaded.content,
            loaded.is_builtin,
            loaded.record_revision,
        )
    path = Path(args.strategy).expanduser().resolve()
    content = path.read_text(encoding="utf-8-sig")
    strategy = parse_strategy(content, registry, source=path.name)
    builtin = BUILTIN_STRATEGIES / f"{strategy.id}.yaml"
    if builtin.is_file() and path != builtin.resolve():
        raise ValueError("Custom strategy file uses a built-in ID")
    record = repository.strategy(strategy.id)
    if record and record.get("archived_at"):
        raise ValueError("The strategy is archived")
    revision = (
        int(str(record["record_revision"]))
        if record
        else repository.file_strategy_revision(strategy.id)
    )
    return registry, strategy, content, path == builtin.resolve(), revision


def _market_bounds(store: ParquetStore) -> tuple[date, date]:
    bounds = store.market_date_bounds()
    if bounds is None:
        raise ValueError(
            "No workspace daily bars. Run sync or use a populated workspace."
        )
    return bounds


def _screen(
    args: argparse.Namespace,
    config: WorkspaceConfig,
    repository: WorkspaceRepository,
) -> tuple[int, dict[str, object]]:
    registry, strategy, yaml_content, builtin, revision = _strategy(
        args, config, repository
    )
    store = ParquetStore(config.data_dir)
    with store.read_snapshot() as read:
        if args.date is not None:
            day = args.date
        else:
            bounds = (
                read.etf_date_bounds()
                if strategy.is_etf_allocation()
                else read.market_date_bounds()
            )
            if bounds is None:
                bounds = read.market_date_bounds()
            if bounds is None:
                raise ValueError(
                    "No workspace daily bars. Run sync or use a populated workspace."
                )
            day = bounds[1]
        result = StrategyRouter(strategy, registry).screen_snapshot(
            read, day, manual_override=args.override
        )
    snapshot_id = repository.save_screen(
        day,
        strategy,
        yaml_content,
        result,
        is_builtin=builtin,
        strategy_revision=revision,
    )
    decision = result.route
    candidates = result.candidates
    attribution = [
        column
        for column in candidates.columns
        if column.startswith(("raw_", "pct_", "contrib_"))
    ]
    return 0, {
        "trade_date": day,
        "strategy": strategy.id,
        **({"trusted_plugin_sha256": args.trust_plugin_sha256} if args.plugin else {}),
        "snapshot_id": snapshot_id,
        "auto_regime": decision.auto_regime if decision is not None else None,
        "effective_regime": decision.effective_regime if decision is not None else None,
        "is_manual_override": decision.is_manual_override
        if decision is not None
        else False,
        "active_sub_strategy": decision.active_sub_strategy
        if decision is not None
        else None,
        "universe_size": result.ranking.height,
        **(
            {
                "target_exposure": decision.target_exposure,
                "market_vol_20d": decision.market_vol_20d,
            }
            if decision is not None and decision.target_exposure is not None
            else {}
        ),
        "candidates": candidates.select(
            "ts_code", "rank_no", "total_score", *attribution
        ).to_dicts(),
    }


def _backtest(
    args: argparse.Namespace,
    config: WorkspaceConfig,
    repository: WorkspaceRepository,
) -> tuple[int, dict[str, object]]:
    registry, strategy, _, _, revision = _strategy(args, config, repository)
    start, end = args.start, args.end
    if start is None or end is None:
        store = ParquetStore(config.data_dir)
        bounds = (
            store.etf_date_bounds()
            if strategy.is_etf_allocation()
            else store.market_date_bounds()
        )
        if bounds is None:
            bounds = _market_bounds(store)
        first, last = bounds
        start, end = start or first, end or last
    overrides: dict[str, object] = {
        "initial_cash": args.initial_cash,
        "delist_haircut": args.delist_haircut,
        "lot_size_100": args.lot_size_100,
        "minimum_commission": args.minimum_commission,
        "slippage_bps": args.slippage_bps,
        "commission_rate": args.commission_rate,
        "stamp_duty_rate": args.stamp_duty_rate,
    }
    if args.rebalance_period_days is not None:
        overrides["rebalance_period_days"] = args.rebalance_period_days
    if args.no_regime_rebalance:
        overrides["rebalance_on_regime_change"] = False
    settings = default_portfolio_settings(strategy, overrides)
    # Unlike API jobs, the CLI has no QUEUED/RUNNING row. Block pruning until
    # the backtest audit has durably recorded its pinned input generation.
    with generation_access(config.data_dir):
        result = run_backtest(
            config,
            strategy,
            registry,
            start,
            end,
            settings=settings,
            groups=args.groups,
        )
    audit = json.loads(
        (result.artifact_dir / "audit_summary.json").read_text(encoding="utf-8")
    )
    try:
        repository.save_backtest(
            result.run_id, result.artifact_dir, audit, strategy_revision=revision
        )
    except sqlite3.Error as error:
        raise RuntimeError(
            f"Backtest files saved at {result.artifact_dir}. "
            f"Database write failed: {error}"
        ) from error
    return 0, {
        "run_id": result.run_id,
        **({"trusted_plugin_sha256": args.trust_plugin_sha256} if args.plugin else {}),
        "artifact_dir": result.artifact_dir,
        "audit": audit,
    }


def _sync_etfs(
    args: argparse.Namespace,
    config: WorkspaceConfig,
    repository: WorkspaceRepository,
) -> tuple[int, dict[str, object]]:
    codes = (
        [item.strip() for item in args.codes.split(",") if item.strip()]
        if args.codes
        else DEFAULT_ETF_SYNC_CODES
    )
    result = sync_etf_bars(config, start=args.start, end=args.end, codes=codes)
    return 0, result


def _sync_financials(
    args: argparse.Namespace,
    config: WorkspaceConfig,
    repository: WorkspaceRepository,
) -> tuple[int, dict[str, object]]:
    result = sync_akshare_financials(
        ParquetStore(config.data_dir),
        start=args.start,
        end=args.end,
        yjbb_csv=args.yjbb_csv,
        workers=args.workers,
        database_path=config.database_path,
    )
    return 0, result


def _sync_industry(
    args: argparse.Namespace,
    config: WorkspaceConfig,
    repository: WorkspaceRepository,
) -> tuple[int, dict[str, object]]:
    result = sync_industry_history(
        config,
        provider=args.provider,
        start=args.start,
        end=args.end,
        cadence=args.cadence,
        source_dir=args.source_dir,
    )
    return 0, result


def _industry_diagnostics(
    args: argparse.Namespace,
    config: WorkspaceConfig,
    repository: WorkspaceRepository,
) -> tuple[int, dict[str, object]]:
    if args.start > args.end:
        raise ValueError("End date precedes start date")
    with ParquetStore(config.data_dir).read_snapshot() as read:
        generation = read.directory.name if read.immutable else "flat"
        calendar = read("trade_calendar")
        stocks = read("stock_basic")
        history = read("industry_history")
        snapshots = read("industry_snapshots")
        bars = read.scan("daily_bars", end=args.end).collect()
    diagnostics = diagnose_industry_coverage(
        bars,
        stocks,
        calendar,
        history,
        snapshots,
        start=args.start,
        end=args.end,
        classification=args.classification,
        allow_missing_delisting=args.allow_missing_delisting,
    )
    return 0, {"market_generation": generation, **diagnostics.summary()}


def _strategy_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--strategy",
        default=_DEFAULT_STRATEGY,
        help="workspace strategy ID or YAML path",
    )
    parser.add_argument(
        "--plugin",
        type=Path,
        action="append",
        default=[],
        help="reviewed local Python factor, executed in the CLI process",
    )

    parser.add_argument(
        "--trust-plugin-sha256",
        action="append",
        default=[],
        metavar="DIGEST",
        help="trust these exact plugin bytes (one digest per --plugin, in order)",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="quant-engine", description="TideSeeker local research engine"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    sync_etfs = commands.add_parser(
        "sync-etfs",
        help="synchronize cross-asset ETF bars into isolated etf_bars via BaoStock",
    )
    sync_etfs.add_argument("--start", type=_day, default=date(2013, 1, 1))
    sync_etfs.add_argument("--end", type=_day)
    sync_etfs.add_argument(
        "--codes",
        help="comma-separated ETF codes (default: core cross-asset pool)",
    )
    sync_etfs.set_defaults(handler=_sync_etfs)
    sync_fin = commands.add_parser(
        "sync-financials",
        help="synchronize quasi-PIT quarterly financials from AKShare EastMoney",
    )
    sync_fin.add_argument("--provider", choices=("akshare",), default="akshare")
    sync_fin.add_argument("--start", type=_day, required=True)
    sync_fin.add_argument("--end", type=_day, required=True)
    sync_fin.add_argument(
        "--yjbb-csv",
        type=Path,
        help="optional pre-fetched AKShare stock_yjbb_em CSV",
    )
    sync_fin.add_argument("--workers", type=int, default=1)
    sync_fin.set_defaults(handler=_sync_financials)
    sync_ind = commands.add_parser(
        "sync-industry",
        help="synchronize point-in-time historical industry snapshots",
    )
    sync_ind.add_argument(
        "--provider", choices=("baostock", "local_parquet"), default="baostock"
    )
    sync_ind.add_argument("--start", type=_day)
    sync_ind.add_argument("--end", type=_day)
    sync_ind.add_argument(
        "--cadence",
        choices=("snapshot", "monthly", "quarterly", "weekly"),
        default="snapshot",
    )
    sync_ind.add_argument("--source-dir", type=Path)
    sync_ind.set_defaults(handler=_sync_industry)
    ind_diag = commands.add_parser(
        "industry-diagnostics",
        help="audit historical industry coverage and formal backtest eligibility",
    )
    ind_diag.add_argument("--start", type=_day, required=True)
    ind_diag.add_argument("--end", type=_day, required=True)
    ind_diag.add_argument("--classification")
    ind_diag.add_argument(
        "--allow-missing-delisting",
        action="store_true",
        help="acknowledge that daily delisting-period flags are unavailable",
    )
    ind_diag.set_defaults(handler=_industry_diagnostics)
    sync = commands.add_parser(
        "sync", help="synchronize daily market and financial data"
    )
    sync.add_argument("--start", type=_day, required=True)
    sync.add_argument("--end", type=_day, required=True)
    sync.add_argument(
        "--provider",
        choices=("baostock", "tushare_pro", "local_parquet", "akshare"),
        default="baostock",
    )
    sync.add_argument("--source-dir", type=Path)
    sync.add_argument(
        "--disclosures", type=Path, help="normalized issuer disclosures Parquet"
    )
    sync.add_argument("--run-id", type=UUID)
    sync.set_defaults(handler=_sync)

    regime = commands.add_parser(
        "regime", help="rebuild and read market regime observations"
    )
    regime.add_argument("--date", type=_day)
    regime.set_defaults(handler=_regime)

    screen = commands.add_parser("screen", help="rank candidates for one trading date")
    _strategy_arguments(screen)
    screen.add_argument("--date", type=_day)
    screen.add_argument("--override", "--override-regime", choices=tuple(MarketRegime))
    screen.set_defaults(handler=_screen)

    backtest = commands.add_parser(
        "backtest", help="run both research and portfolio validation"
    )
    _strategy_arguments(backtest)
    backtest.add_argument("--start", type=_day)
    backtest.add_argument("--end", type=_day)
    backtest.add_argument("--groups", type=int, choices=(5, 10), default=5)
    defaults = PortfolioSettings()
    backtest.add_argument("--initial-cash", type=float, default=defaults.initial_cash)
    backtest.add_argument(
        "--rebalance-period-days",
        type=int,
        help="Default: 20 for multi-factor built-ins, else 5",
    )
    backtest.add_argument("--no-regime-rebalance", action="store_true")
    backtest.add_argument(
        "--delist-haircut", type=float, default=defaults.delist_haircut
    )
    backtest.add_argument("--lot-size-100", action="store_true")
    backtest.add_argument(
        "--minimum-commission", type=float, default=defaults.minimum_commission
    )
    backtest.add_argument("--slippage-bps", type=float, default=defaults.slippage_bps)
    backtest.add_argument(
        "--commission-rate", type=float, default=defaults.commission_rate
    )
    backtest.add_argument(
        "--stamp-duty-rate", type=float, default=defaults.stamp_duty_rate
    )
    backtest.set_defaults(handler=_backtest)

    prune = commands.add_parser(
        "prune-market-generations",
        help="preview old market generations eligible for explicit cleanup",
    )
    prune.add_argument("--workspace", type=Path, required=True)
    prune.add_argument("--apply", action="store_true", help="perform the cleanup")
    prune.add_argument("--keep", type=int, default=2, help="previous generations kept")
    prune.add_argument("--min-age-days", type=int, default=7)

    openapi = commands.add_parser(
        "export-openapi", help="export the local API OpenAPI 3.1 schema"
    )
    openapi.add_argument("--output", type=Path)
    return parser


def _json_value(value: object) -> str:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"Unexpected JSON value: {type(value).__name__}")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "export-openapi":
        from quant_engine.local_api import create_openapi_app

        content = (
            json.dumps(
                create_openapi_app().openapi(),
                indent=2,
                ensure_ascii=False,
                allow_nan=False,
            )
            + "\n"
        )
        if args.output is None:
            sys.stdout.write(content)
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(content, encoding="utf-8")
        return 0
    try:
        if args.command == "prune-market-generations":
            result = prune_generations(
                args.workspace.expanduser() / "data",
                apply=args.apply,
                keep=args.keep,
                min_age_days=args.min_age_days,
            )
            print(json.dumps(result, allow_nan=False))
            return 0
        config = initialize_workspace()
        initialize_database(config.database_path)
        repository = WorkspaceRepository(config.database_path)
        command = cast(_Command, args.handler)
        status, result = command(args, config, repository)
        print(json.dumps(result, default=_json_value, allow_nan=False))
        return status
    except (
        OSError,
        ValueError,
        RuntimeError,
        ProviderError,
        sqlite3.Error,
        pl.exceptions.PolarsError,
    ) as error:
        print(f"quant-engine: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
