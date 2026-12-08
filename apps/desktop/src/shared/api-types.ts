export interface paths {
    "/api/v1/system/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get System Health
         * @description Pure in-memory liveness probe; do not add storage or database access.
         */
        get: operations["getSystemHealth"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/system/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get System Status */
        get: operations["getSystemStatus"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/jobs/{job_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Job */
        get: operations["getJob"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/jobs/{job_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Job */
        post: operations["cancelJob"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/data/coverage": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Data Coverage */
        get: operations["getDataCoverage"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/data/sync": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Start Data Sync */
        post: operations["startDataSync"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/regime/latest": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Latest Regime */
        get: operations["getLatestRegime"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/screening/run": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Run Screening */
        post: operations["runScreening"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/screening/snapshots": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Screening Snapshots */
        get: operations["listScreeningSnapshots"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/screening/snapshots/{snapshot_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Screening Snapshot */
        get: operations["getScreeningSnapshot"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/strategies": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Strategies */
        get: operations["listStrategies"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/backtests": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Backtests */
        get: operations["listBacktests"];
        put?: never;
        /** Start Backtest */
        post: operations["startBacktest"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/backtests/{run_id}/nav": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Backtest Nav */
        get: operations["getBacktestNav"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/backtests/{run_id}/quantiles": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Backtest Quantiles */
        get: operations["getBacktestQuantiles"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/backtests/{run_id}/trades": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Backtest Trades */
        get: operations["listBacktestTrades"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/backtests/{run_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Backtest Detail */
        get: operations["getBacktestDetail"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** BacktestDetailResponse */
        BacktestDetailResponse: {
            /** Run Id */
            run_id: string;
            /** Strategy Id */
            strategy_id: string | null;
            /** Strategy Version */
            strategy_version: string | null;
            /** Start Date */
            start_date: string | null;
            /** End Date */
            end_date: string | null;
            /** Created At */
            created_at: string | null;
            /** Audit */
            audit: {
                [key: string]: unknown;
            };
            kpis: components["schemas"]["BacktestKpis"];
            /** Diagnostic Warnings */
            diagnostic_warnings: components["schemas"]["DiagnosticWarning"][];
        } & {
            [key: string]: unknown;
        };
        /** BacktestKpis */
        BacktestKpis: {
            /** Annualized Return */
            annualized_return: number | null;
            /** Max Drawdown */
            max_drawdown: number | null;
            /** Sharpe Ratio */
            sharpe_ratio: number | null;
            /** Win Rate */
            win_rate: number | null;
        } & {
            [key: string]: unknown;
        };
        /** BacktestNavPoint */
        BacktestNavPoint: {
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /**
             * Signal Date
             * Format: date
             */
            signal_date: string;
            /** Signal Regime */
            signal_regime: string | null;
            /** Cash */
            cash: number;
            /** Market Value */
            market_value: number;
            /** Equity */
            equity: number;
            /** Nav */
            nav: number | null;
            /** Positions */
            positions: number;
            /** Pending Sells */
            pending_sells: number;
            /** Drawdown */
            drawdown: number;
            /** Benchmark Nav */
            benchmark_nav: number | null;
        } & {
            [key: string]: unknown;
        };
        /** BacktestNavResponse */
        BacktestNavResponse: {
            /** Run Id */
            run_id: string;
            /** Items */
            items: components["schemas"]["BacktestNavPoint"][];
            /** Total */
            total: number;
            /**
             * Benchmark
             * @enum {string}
             */
            benchmark: "000300.SH" | "000985.CSI";
        } & {
            [key: string]: unknown;
        };
        /** BacktestQuantileRow */
        BacktestQuantileRow: {
            /** Universe */
            universe: string;
            /** Scope */
            scope: string;
            /** Segment */
            segment: string;
            /** Horizon */
            horizon: number;
            /** Quantile */
            quantile: number;
            /** Days */
            days?: number | null;
            /** Observations */
            observations?: number | null;
            /** Mean Return */
            mean_return?: number | null;
            /** Mean Excess Return */
            mean_excess_return?: number | null;
            /** Win Rate */
            win_rate?: number | null;
            /** Profit Loss Ratio */
            profit_loss_ratio?: number | null;
            /** Monotonicity */
            monotonicity?: number | null;
            /** Rank Ic */
            rank_ic?: number | null;
            /** Icir */
            icir?: number | null;
        } & {
            [key: string]: unknown;
        };
        /** BacktestQuantilesResponse */
        BacktestQuantilesResponse: {
            /** Items */
            items: components["schemas"]["BacktestQuantileRow"][];
            /** Total */
            total: number;
        } & {
            [key: string]: unknown;
        };
        /** BacktestRequest */
        BacktestRequest: {
            /** Strategy Id */
            strategy_id: string;
            /** Start */
            start?: string | null;
            /** End */
            end?: string | null;
            /**
             * Groups
             * @default 5
             * @enum {integer}
             */
            groups: 5 | 10;
            settings?: components["schemas"]["PortfolioSettingsRequest"] | null;
        };
        /** BacktestRunSummary */
        BacktestRunSummary: {
            /** Run Id */
            run_id: string;
            /** Strategy Id */
            strategy_id: string | null;
            /** Strategy Version */
            strategy_version: string | null;
            /** Start Date */
            start_date: string | null;
            /** End Date */
            end_date: string | null;
            /** Total Return */
            total_return: number | null;
            /** Total Turnover */
            total_turnover: number | null;
            /** Trade Count */
            trade_count: number | null;
            /** Pit Mode */
            pit_mode: ("EXACT_ANN_DATE" | "STATUTORY_FALLBACK") | null;
            /** Has Delisted Data */
            has_delisted_data: boolean | null;
            /** Created At */
            created_at: string | null;
        } & {
            [key: string]: unknown;
        };
        /** BacktestTrade */
        BacktestTrade: {
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /**
             * Signal Date
             * Format: date
             */
            signal_date: string;
            /** Ts Code */
            ts_code: string;
            /**
             * Side
             * @enum {string}
             */
            side: "BUY" | "SELL";
            /** Reason */
            reason: string;
            /** Rank No */
            rank_no: number | null;
            /** Adj Shares */
            adj_shares: number | null;
            /** Raw Open */
            raw_open: number | null;
            /** Fill Price */
            fill_price: number | null;
            /** Gross Value */
            gross_value: number | null;
            /** Commission */
            commission: number | null;
            /** Stamp Duty */
            stamp_duty: number | null;
            /** Cash Change */
            cash_change: number | null;
            /** Name */
            name: string | null;
        } & {
            [key: string]: unknown;
        };
        /** BacktestTradesResponse */
        BacktestTradesResponse: {
            /** Items */
            items: components["schemas"]["BacktestTrade"][];
            /** Total */
            total: number;
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
        } & {
            [key: string]: unknown;
        };
        /** BacktestsResponse */
        BacktestsResponse: {
            /** Items */
            items: components["schemas"]["BacktestRunSummary"][];
            /** Total */
            total: number;
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
        } & {
            [key: string]: unknown;
        };
        /** CalendarCoverage */
        CalendarCoverage: {
            /** Start */
            start: string | null;
            /** End */
            end: string | null;
            /** Trading Sessions */
            trading_sessions: number;
        } & {
            [key: string]: unknown;
        };
        /** CoverageWarning */
        CoverageWarning: {
            /** Code */
            code: string;
            /** Severity */
            severity: string;
            /** Message */
            message: string;
        } & {
            [key: string]: unknown;
        };
        /** DailyBarsCoverage */
        DailyBarsCoverage: {
            /** Start */
            start: string | null;
            /** End */
            end: string | null;
            /** Valid Stock Count */
            valid_stock_count: number;
            /** Covered Sessions */
            covered_sessions: number;
            /** Coverage Pct */
            coverage_pct: number;
        } & {
            [key: string]: unknown;
        };
        /** DataCoverageResponse */
        DataCoverageResponse: {
            calendar: components["schemas"]["CalendarCoverage"];
            daily_bars: components["schemas"]["DailyBarsCoverage"];
            /** Index Daily */
            index_daily: {
                [key: string]: components["schemas"]["IndexCoverage"];
            };
            valuation_daily: components["schemas"]["TableCoverage"];
            financial_pit: components["schemas"]["FinancialCoverage"];
            /** Has Delisted */
            has_delisted: boolean;
            /** Warnings */
            warnings: components["schemas"]["CoverageWarning"][];
        } & {
            [key: string]: unknown;
        };
        /** DataSyncRequest */
        DataSyncRequest: {
            /**
             * Provider
             * @enum {string}
             */
            provider: "baostock" | "tushare_pro" | "akshare";
            /**
             * Start
             * Format: date
             */
            start: string;
            /**
             * End
             * Format: date
             */
            end: string;
            /** Run Id */
            run_id?: string | null;
        };
        /** DateBounds */
        DateBounds: {
            /**
             * Start
             * Format: date
             */
            start: string;
            /**
             * End
             * Format: date
             */
            end: string;
        } & {
            [key: string]: unknown;
        };
        /** DiagnosticWarning */
        DiagnosticWarning: {
            /** Code */
            code: string;
            /** Severity */
            severity: string;
            /** Message */
            message: string;
        } & {
            [key: string]: unknown;
        };
        /** ErrorInfo */
        ErrorInfo: {
            /**
             * Code
             * @enum {string}
             */
            code: "INVALID_ARGUMENT" | "UNAUTHORIZED" | "FORBIDDEN_HOST" | "RESOURCE_NOT_FOUND" | "ARTIFACT_MISSING" | "CONFLICT" | "VALIDATION_ERROR" | "INTERNAL_ERROR";
            /** Message */
            message: string;
            /** Details */
            details: unknown | null;
        } & {
            [key: string]: unknown;
        };
        /** ErrorResponse */
        ErrorResponse: {
            error: components["schemas"]["ErrorInfo"];
        } & {
            [key: string]: unknown;
        };
        /** FactorAttribution */
        FactorAttribution: {
            /** Raw */
            raw?: number | null;
            /** Percentile */
            percentile?: number | null;
            /** Contribution */
            contribution?: number | null;
        } & {
            [key: string]: unknown;
        };
        /** FinancialCoverage */
        FinancialCoverage: {
            /** Covered Sessions */
            covered_sessions: number;
            /** Coverage Pct */
            coverage_pct: number;
            /** Pit Mode */
            pit_mode: ("EXACT_ANN_DATE" | "STATUTORY_FALLBACK") | null;
        } & {
            [key: string]: unknown;
        };
        /** FlatScreeningCandidate */
        FlatScreeningCandidate: {
            /** Ts Code */
            ts_code: string;
            /** Rank No */
            rank_no: number;
            /** Total Score */
            total_score: number;
        } & {
            [key: string]: unknown;
        };
        /** HealthResponse */
        HealthResponse: {
            /**
             * Status
             * @constant
             */
            status: "ok";
        } & {
            [key: string]: unknown;
        };
        /** IndexCoverage */
        IndexCoverage: {
            /** Start */
            start: string | null;
            /** End */
            end: string | null;
            /** Covered Sessions */
            covered_sessions: number;
            /** Coverage Pct */
            coverage_pct: number;
        } & {
            [key: string]: unknown;
        };
        /** JobEnvelopeResponse */
        JobEnvelopeResponse: {
            job: components["schemas"]["JobResponse"];
        } & {
            [key: string]: unknown;
        };
        /** JobResponse */
        JobResponse: {
            /** Id */
            id: string;
            /**
             * Job Type
             * @enum {string}
             */
            job_type: "SYNC" | "BACKTEST";
            /**
             * Status
             * @enum {string}
             */
            status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED" | "CANCELLED";
            /** Progress Pct */
            progress_pct: number;
            /** Stage */
            stage: string;
            /** Message */
            message: string | null;
            /** Params */
            params: {
                [key: string]: unknown;
            };
            /** Result */
            result: {
                [key: string]: unknown;
            } | null;
            /** Error Message */
            error_message: string | null;
            /** Created At */
            created_at: string;
            /** Started At */
            started_at: string | null;
            /** Finished At */
            finished_at: string | null;
        } & {
            [key: string]: unknown;
        };
        /** PortfolioSettingsRequest */
        PortfolioSettingsRequest: {
            /** Initial Cash */
            initial_cash?: number | null;
            /** Rebalance Period Days */
            rebalance_period_days?: number | null;
            /** Rebalance On Regime Change */
            rebalance_on_regime_change?: boolean | null;
            /** Slippage Bps */
            slippage_bps?: number | null;
            /** Commission Rate */
            commission_rate?: number | null;
            /** Stamp Duty Rate */
            stamp_duty_rate?: number | null;
            /** Lot Size 100 */
            lot_size_100?: boolean | null;
            /** Minimum Commission */
            minimum_commission?: number | null;
            /** Delist Haircut */
            delist_haircut?: number | null;
        };
        /** RegimeEnvelopeResponse */
        RegimeEnvelopeResponse: {
            regime: components["schemas"]["RegimeRecord"] | null;
        } & {
            [key: string]: unknown;
        };
        /** RegimeRecord */
        RegimeRecord: {
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /** Raw Regime */
            raw_regime: string | null;
            /** Confirmed Regime */
            confirmed_regime: string | null;
            /** Is Circuit Breaker */
            is_circuit_breaker: boolean;
            /** Days In Regime */
            days_in_regime: number;
            /** Cooldown Remaining */
            cooldown_remaining: number;
            /** Confidence Score */
            confidence_score: number | null;
            /** Breadth Ma20 */
            breadth_ma20: number | null;
            /** Comp Idx Dev */
            comp_idx_dev: number | null;
            /** Comp Ma20 Slope */
            comp_ma20_slope: number | null;
            /** Style Spread 20D */
            style_spread_20d: number | null;
            /** Mkt Amt Ratio */
            mkt_amt_ratio: number | null;
            /** Panic Drop Ratio */
            panic_drop_ratio: number | null;
        } & {
            [key: string]: unknown;
        };
        /** ScreeningRunRequest */
        ScreeningRunRequest: {
            /**
             * Strategy Id
             * @default a_share_regime_v1
             */
            strategy_id: string;
            /** Trade Date */
            trade_date?: string | null;
            /** Manual Override */
            manual_override?: ("BULL_LARGE" | "BULL_SMALL" | "OSC_LARGE" | "OSC_SMALL" | "BEAR_RISK_OFF") | null;
        };
        /** ScreeningRunResponse */
        ScreeningRunResponse: {
            /**
             * Status
             * @enum {string}
             */
            status: "ok" | "no_regime" | "cash_only";
            /** Snapshot Id */
            snapshot_id: number | null;
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /** Strategy Id */
            strategy_id: string;
            /** Auto Regime */
            auto_regime: string | null;
            /** Effective Regime */
            effective_regime: string | null;
            /** Is Manual Override */
            is_manual_override: boolean;
            /** Active Sub Strategy */
            active_sub_strategy: string | null;
            /** Universe Size */
            universe_size: number;
            /** Candidates */
            candidates: components["schemas"]["FlatScreeningCandidate"][];
        } & {
            [key: string]: unknown;
        };
        /** ScreeningSnapshotCandidate */
        ScreeningSnapshotCandidate: {
            /** Ts Code */
            ts_code: string;
            /** Rank No */
            rank_no: number;
            /** Total Score */
            total_score: number;
            /** Factor Breakdown */
            factor_breakdown: {
                [key: string]: components["schemas"]["FactorAttribution"];
            };
            /** Risk Tags */
            risk_tags: string[];
            /** User Action */
            user_action: string | null;
            /** User Note */
            user_note: string | null;
            /** Name */
            name: string | null;
            /** Industry L1 */
            industry_l1: string | null;
            /** Close */
            close: number | null;
            /** Pct Chg */
            pct_chg: number | null;
        } & {
            [key: string]: unknown;
        };
        /** ScreeningSnapshotResponse */
        ScreeningSnapshotResponse: {
            /** Id */
            id: number;
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /** Strategy Id */
            strategy_id: string;
            /** Auto Regime */
            auto_regime: string;
            /** Effective Regime */
            effective_regime: string;
            /** Is Manual Override */
            is_manual_override: boolean;
            /** Active Sub Strategy */
            active_sub_strategy: string | null;
            /** Universe Size */
            universe_size: number;
            /** Candidates */
            candidates: components["schemas"]["ScreeningSnapshotCandidate"][];
        } & {
            [key: string]: unknown;
        };
        /** ScreeningSnapshotSummary */
        ScreeningSnapshotSummary: {
            /** Id */
            id: number;
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /** Strategy Id */
            strategy_id: string;
            /** Auto Regime */
            auto_regime: string;
            /** Effective Regime */
            effective_regime: string;
            /** Is Manual Override */
            is_manual_override: boolean;
            /** Active Sub Strategy */
            active_sub_strategy: string | null;
            /** Universe Size */
            universe_size: number;
        } & {
            [key: string]: unknown;
        };
        /** ScreeningSnapshotsResponse */
        ScreeningSnapshotsResponse: {
            /** Items */
            items: components["schemas"]["ScreeningSnapshotSummary"][];
            /** Total */
            total: number;
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
        } & {
            [key: string]: unknown;
        };
        /** StrategiesResponse */
        StrategiesResponse: {
            /** Items */
            items: components["schemas"]["StrategyMetadata"][];
            /** Total */
            total: number;
        } & {
            [key: string]: unknown;
        };
        /** StrategyMetadata */
        StrategyMetadata: {
            /** Id */
            id: string;
            /** Version */
            version: string;
            /** Is Builtin */
            is_builtin: boolean;
            /** Is Active */
            is_active: boolean;
            /** Content Hash */
            content_hash: string;
        } & {
            [key: string]: unknown;
        };
        /** SystemStatusResponse */
        SystemStatusResponse: {
            /** Workspace Dir */
            workspace_dir: string;
            /** Schema Version */
            schema_version: number;
            /** Tushare Configured */
            tushare_configured: boolean;
            market_date_bounds: components["schemas"]["DateBounds"] | null;
            /** Latest Regime Date */
            latest_regime_date: string | null;
            latest_regime: components["schemas"]["RegimeRecord"] | null;
            /** Active Jobs Count */
            active_jobs_count: number;
        } & {
            [key: string]: unknown;
        };
        /** TableCoverage */
        TableCoverage: {
            /** Covered Sessions */
            covered_sessions: number;
            /** Coverage Pct */
            coverage_pct: number;
        } & {
            [key: string]: unknown;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    getSystemHealth: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HealthResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    getSystemStatus: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SystemStatusResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    getJob: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    cancelJob: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    getDataCoverage: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DataCoverageResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    startDataSync: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DataSyncRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobEnvelopeResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    getLatestRegime: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegimeEnvelopeResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    runScreening: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ScreeningRunRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ScreeningRunResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    listScreeningSnapshots: {
        parameters: {
            query?: {
                strategy_id?: string | null;
                start?: string | null;
                end?: string | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ScreeningSnapshotsResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    getScreeningSnapshot: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                snapshot_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ScreeningSnapshotResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    listStrategies: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StrategiesResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    listBacktests: {
        parameters: {
            query?: {
                strategy_id?: string | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BacktestsResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    startBacktest: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BacktestRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobEnvelopeResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    getBacktestNav: {
        parameters: {
            query?: {
                benchmark?: "000300.SH" | "000985.CSI";
                downsample?: number | null;
            };
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BacktestNavResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    getBacktestQuantiles: {
        parameters: {
            query?: {
                universe?: ("theoretical" | "tradable") | null;
                scope?: ("ALL" | "REGIME" | "YEAR") | null;
                segment?: string | null;
                horizon?: number | null;
            };
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BacktestQuantilesResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    listBacktestTrades: {
        parameters: {
            query?: {
                ts_code?: string | null;
                side?: ("BUY" | "SELL") | null;
                reason?: string | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BacktestTradesResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    getBacktestDetail: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BacktestDetailResponse"];
                };
            };
            /** @description Invalid argument */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Forbidden host */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Resource not found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Request validation error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            /** @description Internal error */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
}
