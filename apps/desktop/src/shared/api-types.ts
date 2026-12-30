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
    "/api/v1/workspace/versions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Versions */
        get: operations["listMarketVersions"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/workspace/versions/cleanup": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cleanup */
        post: operations["cleanupMarketVersions"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/workspace/backup/export": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Export */
        post: operations["exportWorkspaceBackup"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/workspace/backup/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview */
        post: operations["previewWorkspaceBackup"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/workspace/backup/restore": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Restore */
        post: operations["restoreWorkspaceBackup"];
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
    "/api/v1/data/sync-runs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Data Sync Runs */
        get: operations["listDataSyncRuns"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/data/sync-runs/{run_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Data Sync Run */
        get: operations["getDataSyncRun"];
        put?: never;
        post?: never;
        /** Delete Data Sync Run */
        delete: operations["deleteDataSyncRun"];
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
        /** Create Strategy */
        post: operations["createStrategy"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/strategies/{strategy_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Strategy Detail */
        get: operations["getStrategyDetail"];
        /** Update Strategy */
        put: operations["updateStrategy"];
        post?: never;
        /** Purge Strategy */
        delete: operations["deleteStrategy"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/strategies/validate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Validate Strategy */
        post: operations["validateStrategy"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/strategies/{strategy_id}/archive": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Archive Strategy */
        put: operations["setStrategyArchive"];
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
    "/api/v1/screening/snapshots/{snapshot_id}/candidates/{ts_code}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Update Screening Candidate */
        patch: operations["updateScreeningCandidate"];
        trace?: never;
    };
    "/api/v1/accounts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Trading Accounts */
        get: operations["listTradingAccounts"];
        put?: never;
        /** Create Trading Account */
        post: operations["createTradingAccount"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/accounts/{account_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Trading Account */
        delete: operations["deleteTradingAccount"];
        options?: never;
        head?: never;
        /** Update Trading Account */
        patch: operations["updateTradingAccount"];
        trace?: never;
    };
    "/api/v1/accounts/{account_id}/cash-flows": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Account Cash Flows */
        get: operations["listAccountCashFlows"];
        put?: never;
        /** Create Account Cash Flow */
        post: operations["createAccountCashFlow"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/accounts/{account_id}/calibrate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Calibrate Trading Account */
        post: operations["calibrateTradingAccount"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/accounts/{account_id}/cash-flows/{flow_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Account Cash Flow */
        delete: operations["deleteAccountCashFlow"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/accounts/{account_id}/claim-trades": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Claim Unassigned Trades */
        post: operations["claimUnassignedTrades"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/journal/trades": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Journal Trades */
        get: operations["listJournalTrades"];
        put?: never;
        /** Create Journal Trade */
        post: operations["createJournalTrade"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/journal/performance": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Journal Performance */
        get: operations["getJournalPerformance"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/journal/trades/batch": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Batch Create Journal Trades */
        post: operations["batchCreateJournalTrades"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/journal/trades/{trade_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Journal Trade */
        delete: operations["deleteJournalTrade"];
        options?: never;
        head?: never;
        /** Update Journal Trade */
        patch: operations["updateJournalTrade"];
        trace?: never;
    };
    "/api/v1/journal/trades/{trade_id}/partial-close": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Partial Close Journal Trade */
        post: operations["partialCloseJournalTrade"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/stocks/directory": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Stock Directory */
        get: operations["listStockDirectory"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/stocks/{ts_code}/daily-records": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Stock Daily Records */
        get: operations["getStockDailyRecords"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/stocks/{ts_code}/bars": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Stock Bars */
        get: operations["getStockBars"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/stocks/{ts_code}/attribution": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Stock Attribution */
        get: operations["getStockAttribution"];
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
        /** Purge Backtest */
        delete: operations["deleteBacktest"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/backtests/{run_id}/archive": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Archive Backtest */
        put: operations["setBacktestArchive"];
        post?: never;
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
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** AccountCashFlowCreateRequest */
        AccountCashFlowCreateRequest: {
            /**
             * Flow Date
             * Format: date
             */
            flow_date: string;
            /**
             * Flow Type
             * @enum {string}
             */
            flow_type: "DEPOSIT" | "WITHDRAW";
            /** Amount */
            amount: number;
            /** Note */
            note?: string | null;
        };
        /** AccountCashFlowDeleteResponse */
        AccountCashFlowDeleteResponse: {
            /**
             * Deleted
             * @constant
             */
            deleted: true;
            /** Id */
            id: number;
            account: components["schemas"]["TradingAccountSummary"];
        };
        /** AccountCashFlowItem */
        AccountCashFlowItem: {
            /** Id */
            id: number;
            /** Account Id */
            account_id: number;
            /**
             * Flow Date
             * Format: date
             */
            flow_date: string;
            /**
             * Flow Type
             * @enum {string}
             */
            flow_type: "DEPOSIT" | "WITHDRAW" | "CALIBRATION";
            /** Amount */
            amount: number;
            /** Note */
            note?: string | null;
            /** Created At */
            created_at: string;
        };
        /** AccountCashFlowMutationResponse */
        AccountCashFlowMutationResponse: {
            cash_flow: components["schemas"]["AccountCashFlowItem"];
            account: components["schemas"]["TradingAccountSummary"];
        };
        /** AccountCashFlowsResponse */
        AccountCashFlowsResponse: {
            /** Items */
            items: components["schemas"]["AccountCashFlowItem"][];
            /** Total */
            total: number;
        };
        /** ArchiveRequest */
        ArchiveRequest: {
            /** Archived */
            archived: boolean;
            /** Expected Revision */
            expected_revision: number;
        };
        /** ArchiveResponse */
        ArchiveResponse: {
            /** Archived At */
            archived_at: string | null;
            /** Record Revision */
            record_revision: number;
        };
        /** AvailableFactor */
        AvailableFactor: {
            /** Id */
            id: string;
            /** Lookback Days */
            lookback_days: number;
            /** Default Direction */
            default_direction: ("asc" | "desc") | null;
            /** Requires Fundamental */
            requires_fundamental: boolean;
            /** Display Name */
            display_name: string;
            /** Category */
            category: string;
        };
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
            /** Signal Date */
            signal_date: string | null;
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
            /** Archived At */
            archived_at?: string | null;
            /** Record Revision */
            record_revision?: number | null;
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
        /** BackupPath */
        BackupPath: {
            /** File */
            file: string;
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
        /** CandidateUpdateResponse */
        CandidateUpdateResponse: {
            /** Snapshot Id */
            snapshot_id: number;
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
            user_action: ("WATCH" | "BOUGHT" | "SKIPPED") | null;
            /** User Note */
            user_note: string | null;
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
        /** DailyRecord */
        DailyRecord: {
            /**
             * Date
             * Format: date
             */
            date: string;
            /**
             * Status
             * @enum {string}
             */
            status: "RECORDED" | "SUSPENSION_FLAG" | "MISSING" | "NON_TRADING" | "CALENDAR_UNKNOWN" | "NOT_LISTED" | "DELISTED" | "LISTING_UNKNOWN" | "PENDING";
            bar: components["schemas"]["DailyRecordValues"] | null;
        };
        /** DailyRecordValues */
        DailyRecordValues: {
            /** Open */
            open: number | null;
            /** High */
            high: number | null;
            /** Low */
            low: number | null;
            /** Close */
            close: number | null;
            /** Volume */
            volume: number | null;
            /** Amount */
            amount: number | null;
            /** Total Mv */
            total_mv: number | null;
        };
        /** DataCoverageResponse */
        DataCoverageResponse: {
            latest_sync?: components["schemas"]["SyncPublication"] | null;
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
            repair?: components["schemas"]["SyncRepairRequest"] | null;
        };
        /** DataSyncRunDeleteResponse */
        DataSyncRunDeleteResponse: {
            /** Id */
            id: string;
            /** Deleted */
            deleted: boolean;
            /**
             * Cleanup Pending
             * @default false
             */
            cleanup_pending: boolean;
        };
        /** DataSyncRunDetailResponse */
        DataSyncRunDetailResponse: {
            /**
             * Publication Held
             * @default false
             */
            publication_held: boolean;
            /** Review Issues */
            review_issues?: components["schemas"]["SyncReviewIssue"][];
            /** Record Revision */
            record_revision: number;
            /** Id */
            id: string;
            /** Provider */
            provider: string;
            /** Sync Scope */
            sync_scope: string;
            /** Status */
            status: string;
            /** Pit Mode */
            pit_mode: string | null;
            /** St Mode */
            st_mode: string | null;
            /** Mv Mode */
            mv_mode: string | null;
            /** Has Delisted */
            has_delisted: boolean | null;
            /** Created At */
            created_at: string | null;
            /** Total */
            total: number;
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Checkpoints */
            checkpoints: components["schemas"]["SyncCheckpointItem"][];
        };
        /** DataSyncRunItem */
        DataSyncRunItem: {
            /**
             * Publication Held
             * @default false
             */
            publication_held: boolean;
            /** Record Revision */
            record_revision: number;
            /** Id */
            id: string;
            /** Provider */
            provider: string;
            /** Sync Scope */
            sync_scope: string;
            /** Status */
            status: string;
            /** Pit Mode */
            pit_mode: string | null;
            /** St Mode */
            st_mode: string | null;
            /** Mv Mode */
            mv_mode: string | null;
            /** Has Delisted */
            has_delisted: boolean | null;
            /** Created At */
            created_at: string | null;
            checkpoints: components["schemas"]["SyncCheckpointCounts"];
        };
        /** DataSyncRunsResponse */
        DataSyncRunsResponse: {
            /** Items */
            items: components["schemas"]["DataSyncRunItem"][];
            /** Total */
            total: number;
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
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
            code: "INVALID_ARGUMENT" | "UNAUTHORIZED" | "FORBIDDEN_HOST" | "FORBIDDEN" | "RESOURCE_NOT_FOUND" | "ARTIFACT_MISSING" | "CONFLICT" | "VALIDATION_ERROR" | "INTERNAL_ERROR";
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
        /** EtfAllocationConfig */
        EtfAllocationConfig: {
            /**
             * Mode
             * @enum {string}
             */
            mode: "inverse_vol_rp" | "equal_weight";
            /** Symbols */
            symbols: string[];
            /**
             * Vol Window Days
             * @default 60
             */
            vol_window_days: number;
            /**
             * Max Weight
             * @default 0.5
             */
            max_weight: number;
            /**
             * Rebalance Deadband
             * @default 0.05
             */
            rebalance_deadband: number;
        };
        /** ExecutionPlanSummary */
        ExecutionPlanSummary: {
            /** Account Id */
            account_id?: number | null;
            /** Account Name */
            account_name?: string | null;
            /** Account Capital */
            account_capital?: number | null;
            /** Current Market Value */
            current_market_value?: number | null;
            /** Current Cash */
            current_cash?: number | null;
            /** Estimated Sell Proceeds */
            estimated_sell_proceeds?: number | null;
            /** Available Buy Budget */
            available_buy_budget?: number | null;
            /** Last Calibration Date */
            last_calibration_date?: string | null;
            /** Capital Warning */
            capital_warning?: string | null;
            /**
             * Open Holdings Count
             * @default 0
             */
            open_holdings_count: number;
            /**
             * Sell Holdings Count
             * @default 0
             */
            sell_holdings_count: number;
            /**
             * Trim Holdings Count
             * @default 0
             */
            trim_holdings_count: number;
            /**
             * Retained Holdings Count
             * @default 0
             */
            retained_holdings_count: number;
            /**
             * Available Buy Slots
             * @default 0
             */
            available_buy_slots: number;
            /**
             * Planned Buy Count
             * @default 0
             */
            planned_buy_count: number;
            /** Current Exposure */
            current_exposure?: number | null;
            /** Post Sell Exposure */
            post_sell_exposure?: number | null;
            /** Target Exposure */
            target_exposure?: number | null;
            /** Per Buy Target Weight */
            per_buy_target_weight?: number | null;
        } & {
            [key: string]: unknown;
        };
        /** ExposureOverlay */
        ExposureOverlay: {
            /**
             * Mode
             * @enum {string}
             */
            mode: "vol_prop" | "vol_slot";
            /** Target Vol */
            target_vol: number;
            /**
             * Min Exposure
             * @default 0.2
             */
            min_exposure: number;
            /**
             * Defensive Cap
             * @default 1
             */
            defensive_cap: number;
            /**
             * Deadband
             * @default 0.15
             */
            deadband: number;
            /**
             * Min Slots
             * @default 1
             */
            min_slots: number;
            /**
             * Reentry Cooldown Days
             * @default 10
             */
            reentry_cooldown_days: number;
        };
        /** FactorAttribution */
        FactorAttribution: {
            /** Raw */
            raw?: number | null;
            /** Percentile */
            percentile?: number | null;
            /** Contribution */
            contribution?: number | null;
        };
        /** FactorContributionItem */
        FactorContributionItem: {
            /** Factor Id */
            factor_id: string;
            /** Raw Value */
            raw_value: number | null;
            /** Percentile */
            percentile: number | null;
            /** Weight */
            weight: number | null;
            /** Contribution */
            contribution: number | null;
            /** Excess Contribution */
            excess_contribution: number | null;
        };
        /** FactorWeight */
        FactorWeight: {
            /** Id */
            id: string;
            /** Weight */
            weight: number;
            /** Direction */
            direction?: ("asc" | "desc") | null;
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
        /** HoldingAdvisory */
        HoldingAdvisory: {
            /** Trade Id */
            trade_id: number;
            /** Ts Code */
            ts_code: string;
            /** Name */
            name?: string | null;
            /** Industry L1 */
            industry_l1?: string | null;
            /**
             * Entry Date
             * Format: date
             */
            entry_date: string;
            /** Entry Price */
            entry_price: number;
            /** Entry Shares */
            entry_shares: number;
            /** Holding Trading Days */
            holding_trading_days: number;
            /** Rebalance Period Days */
            rebalance_period_days: number;
            /** Is Rebalance Due */
            is_rebalance_due: boolean;
            /** Current Close */
            current_close?: number | null;
            /** Unrealized Return Pct */
            unrealized_return_pct?: number | null;
            /** Current Rank */
            current_rank?: number | null;
            /** Current Score */
            current_score?: number | null;
            /** Sell Rank Buffer */
            sell_rank_buffer?: number | null;
            /** Current Market Value */
            current_market_value?: number | null;
            /** Current Weight */
            current_weight?: number | null;
            /** Target Weight */
            target_weight?: number | null;
            /** Sell Ratio */
            sell_ratio?: number | null;
            /** Suggested Sell Shares */
            suggested_sell_shares?: number | null;
            /** Remaining Shares */
            remaining_shares?: number | null;
            /**
             * Action
             * @enum {string}
             */
            action: "SELL" | "TRIM" | "WATCH" | "HOLD";
            /** Reason Code */
            reason_code: string;
            /** Reason Text */
            reason_text: string;
            /** Risk Warnings */
            risk_warnings?: string[];
            /**
             * Strategy Linked
             * @default true
             */
            strategy_linked: boolean;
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
        /** JournalMonthlyReturn */
        JournalMonthlyReturn: {
            /** Month */
            month: string;
            /** Portfolio Return */
            portfolio_return: number;
            /** Benchmark Return */
            benchmark_return?: number | null;
            /** Excess Return */
            excess_return?: number | null;
            /** Pnl */
            pnl: number;
            /** Trade Count */
            trade_count: number;
        };
        /** JournalNavPoint */
        JournalNavPoint: {
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /** Equity */
            equity: number;
            /** Cash */
            cash: number;
            /** Market Value */
            market_value: number;
            /** Nav */
            nav: number;
            /** Cumulative Return */
            cumulative_return: number;
            /** Drawdown */
            drawdown: number;
            /** Exposure */
            exposure: number;
            /** Positions */
            positions: number;
            /** Benchmark Nav */
            benchmark_nav?: number | null;
            /** Signal Regime */
            signal_regime?: string | null;
        };
        /** JournalOpenPosition */
        JournalOpenPosition: {
            /** Trade Id */
            trade_id: number;
            /** Ts Code */
            ts_code: string;
            /** Name */
            name?: string | null;
            /** Industry L1 */
            industry_l1?: string | null;
            /** Strategy Id */
            strategy_id?: string | null;
            /**
             * Entry Date
             * Format: date
             */
            entry_date: string;
            /** Entry Price */
            entry_price: number;
            /** Entry Shares */
            entry_shares: number;
            /** Current Close */
            current_close: number;
            /** Market Value */
            market_value: number;
            /** Cost Basis */
            cost_basis: number;
            /** Weight */
            weight?: number | null;
            /** Unrealized Pnl */
            unrealized_pnl: number;
            /** Unrealized Return Pct */
            unrealized_return_pct?: number | null;
            /** Holding Trading Days */
            holding_trading_days: number;
        };
        /** JournalPerformanceKpis */
        JournalPerformanceKpis: {
            /** Initial Capital */
            initial_capital: number;
            /**
             * Net Deposits
             * @default 0
             */
            net_deposits: number;
            /**
             * Calibration Total
             * @default 0
             */
            calibration_total: number;
            /** Last Calibration Date */
            last_calibration_date?: string | null;
            /** Current Equity */
            current_equity: number;
            /** Current Cash */
            current_cash: number;
            /** Current Market Value */
            current_market_value: number;
            /** Current Exposure */
            current_exposure: number;
            /** Total Return */
            total_return: number;
            /** Annualized Return */
            annualized_return?: number | null;
            /** Max Drawdown */
            max_drawdown: number;
            /** Max Drawdown Date */
            max_drawdown_date?: string | null;
            /** Sharpe Ratio */
            sharpe_ratio?: number | null;
            /** Total Pnl */
            total_pnl: number;
            /** Realized Pnl */
            realized_pnl: number;
            /** Unrealized Pnl */
            unrealized_pnl: number;
            /** Total Estimated Fees */
            total_estimated_fees: number;
            /** Benchmark Return */
            benchmark_return?: number | null;
            /** Excess Return */
            excess_return?: number | null;
            /** Total Trades */
            total_trades: number;
            /** Open Trades */
            open_trades: number;
            /** Closed Trades */
            closed_trades: number;
            /** Win Rate */
            win_rate?: number | null;
            /** Profit Loss Ratio */
            profit_loss_ratio?: number | null;
            /** Avg Holding Days */
            avg_holding_days?: number | null;
            /** Avg Excess Vs Topk */
            avg_excess_vs_topk?: number | null;
        };
        /** JournalPerformanceResponse */
        JournalPerformanceResponse: {
            /** Has Trades */
            has_trades: boolean;
            /** Strategy Id */
            strategy_id?: string | null;
            /** Account Id */
            account_id?: number | null;
            /** Account Name */
            account_name?: string | null;
            /**
             * Benchmark
             * @enum {string}
             */
            benchmark: "000300.SH" | "000985.CSI";
            /** Include Fees */
            include_fees: boolean;
            /** Start Date */
            start_date?: string | null;
            /** End Date */
            end_date?: string | null;
            /**
             * Capital Source
             * @enum {string}
             */
            capital_source: "NONE" | "USER" | "INFERRED_PEAK_COST" | "ACCOUNT";
            /** Warnings */
            warnings?: components["schemas"]["DiagnosticWarning"][];
            kpis: components["schemas"]["JournalPerformanceKpis"];
            /** Nav Series */
            nav_series?: components["schemas"]["JournalNavPoint"][];
            /** Monthly Returns */
            monthly_returns?: components["schemas"]["JournalMonthlyReturn"][];
            /** Open Positions */
            open_positions?: components["schemas"]["JournalOpenPosition"][];
            /** Symbol Attribution */
            symbol_attribution?: components["schemas"]["JournalSymbolAttribution"][];
            /** Regime Attribution */
            regime_attribution?: components["schemas"]["JournalRegimeAttribution"][];
        };
        /** JournalRegimeAttribution */
        JournalRegimeAttribution: {
            /** Regime */
            regime: string;
            /** Trade Count */
            trade_count: number;
            /** Closed Count */
            closed_count: number;
            /** Win Rate */
            win_rate?: number | null;
            /** Avg Return Pct */
            avg_return_pct?: number | null;
            /** Total Pnl */
            total_pnl: number;
        };
        /** JournalSummary */
        JournalSummary: {
            /** Total Trades */
            total_trades: number;
            /** Open Trades */
            open_trades: number;
            /** Closed Trades */
            closed_trades: number;
            /** Win Rate */
            win_rate: number | null;
            /** Avg Realized Return Pct */
            avg_realized_return_pct: number | null;
            /** Avg Excess Return Pct */
            avg_excess_return_pct: number | null;
        };
        /** JournalSymbolAttribution */
        JournalSymbolAttribution: {
            /** Ts Code */
            ts_code: string;
            /** Name */
            name?: string | null;
            /** Trade Count */
            trade_count: number;
            /** Closed Count */
            closed_count: number;
            /** Open Count */
            open_count: number;
            /** Realized Pnl */
            realized_pnl: number;
            /** Unrealized Pnl */
            unrealized_pnl: number;
            /** Total Pnl */
            total_pnl: number;
            /** Win Rate */
            win_rate?: number | null;
        };
        /** JournalTradeBatchCreateRequest */
        JournalTradeBatchCreateRequest: {
            /** Items */
            items: components["schemas"]["JournalTradeCreateRequest"][];
            /**
             * Mark Candidates Bought
             * @default true
             */
            mark_candidates_bought: boolean;
        };
        /** JournalTradeBatchCreateResponse */
        JournalTradeBatchCreateResponse: {
            /** Trades */
            trades: components["schemas"]["JournalTradeItem"][];
            /** Created Count */
            created_count: number;
        };
        /** JournalTradeCreateRequest */
        JournalTradeCreateRequest: {
            /** Ts Code */
            ts_code: string;
            /**
             * Entry Date
             * Format: date
             */
            entry_date: string;
            /** Entry Price */
            entry_price: number;
            /** Entry Shares */
            entry_shares: number;
            /** Exit Date */
            exit_date?: string | null;
            /** Exit Price */
            exit_price?: number | null;
            /** Exit Shares */
            exit_shares?: number | null;
            /** Snapshot Id */
            snapshot_id?: number | null;
            /** Account Id */
            account_id?: number | null;
            /** Benchmark Topk Return Pct */
            benchmark_topk_return_pct?: number | null;
            /** Note */
            note?: string | null;
        };
        /** JournalTradeDeleteResponse */
        JournalTradeDeleteResponse: {
            /** Deleted */
            deleted: boolean;
            /** Id */
            id: number;
        };
        /** JournalTradeItem */
        JournalTradeItem: {
            /** Id */
            id: number;
            /** Ts Code */
            ts_code: string;
            /**
             * Entry Date
             * Format: date
             */
            entry_date: string;
            /** Entry Price */
            entry_price: number;
            /** Entry Shares */
            entry_shares: number;
            /** Exit Date */
            exit_date: string | null;
            /** Exit Price */
            exit_price: number | null;
            /** Exit Shares */
            exit_shares: number | null;
            /** Model Rank At Entry */
            model_rank_at_entry: number | null;
            /** Regime At Entry */
            regime_at_entry: string | null;
            /** Realized Return Pct */
            realized_return_pct: number | null;
            /** Benchmark Topk Return Pct */
            benchmark_topk_return_pct: number | null;
            /** Snapshot Id */
            snapshot_id: number | null;
            /** Note */
            note: string | null;
            /** Created At */
            created_at: string | null;
            /** Updated At */
            updated_at: string | null;
            /** Is Adj Corrected */
            is_adj_corrected: boolean;
            /**
             * Realized Return Source
             * @default UNKNOWN
             * @enum {string}
             */
            realized_return_source: "UNKNOWN" | "PENDING" | "RAW" | "ADJUSTED";
            /**
             * Benchmark Source
             * @default UNKNOWN
             * @enum {string}
             */
            benchmark_source: "UNKNOWN" | "AUTO" | "MANUAL";
            /** Strategy Id */
            strategy_id?: string | null;
            /** Account Id */
            account_id?: number | null;
            /** Account Name */
            account_name?: string | null;
            /** Name */
            name?: string | null;
        };
        /** JournalTradePartialCloseRequest */
        JournalTradePartialCloseRequest: {
            /**
             * Exit Date
             * Format: date
             */
            exit_date: string;
            /** Exit Price */
            exit_price: number;
            /** Exit Shares */
            exit_shares: number;
            /** Note */
            note?: string | null;
        };
        /** JournalTradePartialCloseResponse */
        JournalTradePartialCloseResponse: {
            closed_trade: components["schemas"]["JournalTradeItem"];
            remaining_trade?: components["schemas"]["JournalTradeItem"] | null;
        };
        /** JournalTradePatchRequest */
        JournalTradePatchRequest: {
            /** Exit Date */
            exit_date?: string | null;
            /** Exit Price */
            exit_price?: number | null;
            /** Exit Shares */
            exit_shares?: number | null;
            /** Account Id */
            account_id?: number | null;
            /** Benchmark Topk Return Pct */
            benchmark_topk_return_pct?: number | null;
            /** Note */
            note?: string | null;
        };
        /** JournalTradeResponse */
        JournalTradeResponse: {
            trade: components["schemas"]["JournalTradeItem"];
        };
        /** JournalTradesResponse */
        JournalTradesResponse: {
            /** Items */
            items: components["schemas"]["JournalTradeItem"][];
            /** Total */
            total: number;
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            summary: components["schemas"]["JournalSummary"];
        };
        /** MacroRegimeRecord */
        MacroRegimeRecord: {
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /** Raw Macro Regime */
            raw_macro_regime: string | null;
            /** Macro Regime */
            macro_regime: ("MACRO_BULL" | "MACRO_DEFENSIVE") | null;
            /** Brd20 */
            brd20: number | null;
            /** Brd60 */
            brd60: number | null;
            /** Amt Ratio */
            amt_ratio: number | null;
        } & {
            [key: string]: unknown;
        };
        /** MarketCleanup */
        MarketCleanup: {
            /** Removed */
            removed: string[];
            /** Reclaimed Bytes */
            reclaimed_bytes: number;
        };
        /** MarketCorrectionRequest */
        MarketCorrectionRequest: {
            /** Ts Code */
            ts_code: string;
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "suspension" | "ex_reference" | "trade_totals";
            /** Previous Close */
            previous_close: number;
            /** Reference Price */
            reference_price: number;
            /** Source Url */
            source_url: string;
            totals?: components["schemas"]["TradeTotalsRequest"] | null;
        };
        /** MarketVersion */
        MarketVersion: {
            /** Id */
            id: string;
            /** Modified At */
            modified_at: string;
            /** Source */
            source: string | null;
            /** Start Date */
            start_date: string | null;
            /** End Date */
            end_date: string | null;
            /** Size Bytes */
            size_bytes: number;
            /** Protection */
            protection: ("current" | "rollback" | "recent" | "referenced" | "unknown") | null;
        };
        /** MarketVersions */
        MarketVersions: {
            /** Versions */
            versions: components["schemas"]["MarketVersion"][];
            /** Preview Token */
            preview_token: string | null;
            /** Reclaimable Bytes */
            reclaimable_bytes: number;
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
        /** PreviewConfirmation */
        PreviewConfirmation: {
            /** Preview Token */
            preview_token: string;
        };
        /** PurgeResponse */
        PurgeResponse: {
            /**
             * Deleted
             * @constant
             */
            deleted: true;
            /** Id */
            id: string;
        };
        /** RecentAppearance */
        RecentAppearance: {
            /** Snapshot Id */
            snapshot_id: number;
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /** Strategy Id */
            strategy_id: string;
            /** Regime */
            regime: string;
            /** Rank No */
            rank_no: number;
            /** Total Score */
            total_score: number;
        };
        /** RegimeEnvelopeResponse */
        RegimeEnvelopeResponse: {
            regime: components["schemas"]["RegimeRecord"] | null;
            short_term_sentiment?: components["schemas"]["ShortTermSentimentRecord"] | null;
            macro_regime?: components["schemas"]["MacroRegimeRecord"] | null;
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
        /** RestoreRequest */
        RestoreRequest: {
            /** Preview Token */
            preview_token: string;
            /** File */
            file: string;
            /** Parent */
            parent: string;
        };
        /** RiskTag */
        RiskTag: {
            /** Code */
            code: string;
            /** Severity */
            severity: string;
            /** Summary */
            summary: string;
            /** Ann Date */
            ann_date: string | null;
            /** Event Date */
            event_date: string | null;
        };
        /** ScreeningCandidatePatchRequest */
        ScreeningCandidatePatchRequest: {
            /** User Action */
            user_action?: ("WATCH" | "BOUGHT" | "SKIPPED") | null;
            /** User Note */
            user_note?: string | null;
        };
        /** ScreeningRunRequest */
        ScreeningRunRequest: {
            /**
             * Strategy Id
             * @default a_share_mf_focus_v3
             */
            strategy_id: string;
            /** Trade Date */
            trade_date?: string | null;
            /** Manual Override */
            manual_override?: ("BULL_LARGE" | "BULL_SMALL" | "OSC_LARGE" | "OSC_SMALL" | "BEAR_RISK_OFF") | null;
            /** Account Id */
            account_id?: number | null;
            /** Account Capital */
            account_capital?: number | null;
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
            /** Target Exposure */
            target_exposure?: number | null;
            /** Target Positions */
            target_positions?: number | null;
            /** Max Position Weight */
            max_position_weight?: number | null;
            /** Market Vol 20D */
            market_vol_20d?: number | null;
            /** Sell Rank Buffer */
            sell_rank_buffer?: number | null;
            /** Rebalance Period Days */
            rebalance_period_days?: number | null;
            /** Exposure Mode */
            exposure_mode?: string | null;
            /** Routing Mode */
            routing_mode?: ("macro" | "sentiment" | "regime" | "etf") | null;
            /** Macro Regime */
            macro_regime?: ("MACRO_BULL" | "MACRO_DEFENSIVE") | null;
            execution_summary?: components["schemas"]["ExecutionPlanSummary"] | null;
            /** Holding Advisories */
            holding_advisories?: components["schemas"]["HoldingAdvisory"][];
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
            /** Suggested Action */
            suggested_action?: ("BUY" | "BACKUP" | "HELD" | "SKIP_INDUSTRY" | "SKIP_FULL") | null;
            /** Suggested Weight */
            suggested_weight?: number | null;
            /** Suggested Shares */
            suggested_shares?: number | null;
            /** Suggested Amount */
            suggested_amount?: number | null;
            /** Action Reason */
            action_reason?: string | null;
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
            /** Target Exposure */
            target_exposure?: number | null;
            /** Target Positions */
            target_positions?: number | null;
            /** Max Position Weight */
            max_position_weight?: number | null;
            /** Market Vol 20D */
            market_vol_20d?: number | null;
            /** Sell Rank Buffer */
            sell_rank_buffer?: number | null;
            /** Rebalance Period Days */
            rebalance_period_days?: number | null;
            /** Exposure Mode */
            exposure_mode?: string | null;
            /** Routing Mode */
            routing_mode?: ("macro" | "sentiment" | "regime" | "etf") | null;
            /** Macro Regime */
            macro_regime?: ("MACRO_BULL" | "MACRO_DEFENSIVE") | null;
            execution_summary?: components["schemas"]["ExecutionPlanSummary"] | null;
            /** Holding Advisories */
            holding_advisories?: components["schemas"]["HoldingAdvisory"][];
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
        /** ShortTermSentimentRecord */
        ShortTermSentimentRecord: {
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /** Short Term State */
            short_term_state: string | null;
            /** Is Panic Veto */
            is_panic_veto: boolean;
            /** Is Osc Sentiment Active */
            is_osc_sentiment_active: boolean;
            /** Is Bear Pulse Active */
            is_bear_pulse_active: boolean;
            /** Limit Up Count */
            limit_up_count: number;
            /** Limit Down Count */
            limit_down_count: number;
            /** Limit Up Ratio */
            limit_up_ratio: number | null;
            /** Limit Down Ratio */
            limit_down_ratio: number | null;
            /** Limit Up Down Ratio */
            limit_up_down_ratio: number | null;
            /** Prev Limit Up Premium */
            prev_limit_up_premium: number | null;
            /** Prev Limit Up Win Rate */
            prev_limit_up_win_rate: number | null;
            /** Up Stock Ratio */
            up_stock_ratio: number | null;
            /** Breadth Ma5 */
            breadth_ma5: number | null;
            /** Mkt Amt Ratio */
            mkt_amt_ratio: number | null;
            /** Panic Drop Ratio */
            panic_drop_ratio?: number | null;
            /** Suggested Max Positions */
            suggested_max_positions: number;
            /** Suggested Single Weight */
            suggested_single_weight: number;
            /** Suggested Total Exposure */
            suggested_total_exposure: number;
        } & {
            [key: string]: unknown;
        };
        /** SnapshotAttribution */
        SnapshotAttribution: {
            /** Snapshot Id */
            snapshot_id: number;
            /** Strategy Version */
            strategy_version?: string | null;
            /** Strategy Hash */
            strategy_hash?: string | null;
            /**
             * Weight Source
             * @default UNKNOWN
             * @enum {string}
             */
            weight_source: "UNKNOWN" | "SNAPSHOT" | "STORED_CONTRIBUTION";
            /** Strategy Id */
            strategy_id: string;
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /** Regime */
            regime: string;
            /** Rank No */
            rank_no: number;
            /** Total Score */
            total_score: number;
            /** Factors */
            factors: components["schemas"]["FactorContributionItem"][];
            /** Risk Tags */
            risk_tags: string[];
            /** User Action */
            user_action: ("WATCH" | "BOUGHT" | "SKIPPED") | null;
            /** User Note */
            user_note: string | null;
        };
        /** StockAttributionResponse */
        StockAttributionResponse: {
            /** Ts Code */
            ts_code: string;
            profile: components["schemas"]["StockProfile"] | null;
            latest_bar: components["schemas"]["StockBarItem"] | null;
            snapshot_attribution: components["schemas"]["SnapshotAttribution"] | null;
            /** Risk Tags */
            risk_tags: components["schemas"]["RiskTag"][];
            /** Recent Appearances */
            recent_appearances: components["schemas"]["RecentAppearance"][];
            /** Related Trades */
            related_trades: components["schemas"]["JournalTradeItem"][];
        };
        /** StockBarItem */
        StockBarItem: {
            /**
             * Trade Date
             * Format: date
             */
            trade_date: string;
            /** Open */
            open: number | null;
            /** High */
            high: number | null;
            /** Low */
            low: number | null;
            /** Close */
            close: number | null;
            /** Pre Close */
            pre_close: number | null;
            /** Adj Factor */
            adj_factor: number | null;
            /** Up Limit */
            up_limit: number | null;
            /** Down Limit */
            down_limit: number | null;
            /** Pct Chg */
            pct_chg: number | null;
            /** Volume */
            volume: number | null;
            /** Amount */
            amount: number | null;
            /** Turnover Rate */
            turnover_rate: number | null;
            /** Total Mv */
            total_mv: number | null;
            /** Circ Mv */
            circ_mv: number | null;
            /** Is St */
            is_st: boolean;
            /** Is Suspended */
            is_suspended: boolean;
            /** Confirmed Regime */
            confirmed_regime: string | null;
        };
        /** StockBarsResponse */
        StockBarsResponse: {
            /** Ts Code */
            ts_code: string;
            /**
             * Adjust Mode
             * @enum {string}
             */
            adjust_mode: "qfq" | "hfq" | "none";
            /** Items */
            items: components["schemas"]["StockBarItem"][];
        };
        /** StockDailyRecordsResponse */
        StockDailyRecordsResponse: {
            /** Ts Code */
            ts_code: string;
            /** Name */
            name: string | null;
            /** Items */
            items: components["schemas"]["DailyRecord"][];
        };
        /** StockDirectoryItem */
        StockDirectoryItem: {
            /** Ts Code */
            ts_code: string;
            /** Name */
            name: string;
            /** Is Delisted */
            is_delisted: boolean;
        };
        /** StockDirectoryResponse */
        StockDirectoryResponse: {
            /** Items */
            items: components["schemas"]["StockDirectoryItem"][];
        };
        /** StockProfile */
        StockProfile: {
            /** Ts Code */
            ts_code: string;
            /** Name */
            name: string | null;
            /** Exchange */
            exchange: string | null;
            /** Board */
            board: string | null;
            /** Industry L1 */
            industry_l1: string | null;
            /** List Date */
            list_date: string | null;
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
        /** StrategyArchiveRequest */
        StrategyArchiveRequest: {
            /** Archived */
            archived: boolean;
            /** Expected Revision */
            expected_revision: number;
            /** Expected Content Hash */
            expected_content_hash: string;
        };
        /** StrategyBranchInput */
        StrategyBranchInput: {
            /** Top K */
            top_k: number;
            /** Sell Rank Buffer */
            sell_rank_buffer?: number | null;
            /** Max Position Weight */
            max_position_weight?: number | null;
            /** Max Industry Positions */
            max_industry_positions?: number | null;
            /** Exit Mode */
            exit_mode?: ("rank" | "rules") | null;
            /** Max Holding Days */
            max_holding_days?: number | null;
            /** Stop Loss Pct */
            stop_loss_pct?: number | null;
            /** Trailing Stop Activate Pct */
            trailing_stop_activate_pct?: number | null;
            /** Trailing Stop Drawdown Pct */
            trailing_stop_drawdown_pct?: number | null;
            /** Universe Filters */
            universe_filters?: components["schemas"]["StrategyUniverseFilterInput"][] | null;
            /** Factors */
            factors?: components["schemas"]["StrategyFactorInput"][];
        };
        /** StrategyConfig */
        StrategyConfig: {
            /** Id */
            id: string;
            /** Version */
            version: string;
            /** Universe Filters */
            universe_filters?: components["schemas"]["UniverseFilter"][];
            /** Sub Strategies */
            sub_strategies: {
                [key: string]: components["schemas"]["SubStrategy"];
            };
            /** Routes */
            routes: {
                [key: string]: string;
            };
            /** Macro Routes */
            macro_routes?: {
                [key: string]: string;
            } | null;
            /** Sentiment Routes */
            sentiment_routes?: {
                [key: string]: string;
            } | null;
            exposure_overlay?: components["schemas"]["ExposureOverlay"] | null;
            etf_allocation?: components["schemas"]["EtfAllocationConfig"] | null;
        };
        /** StrategyConfigInput */
        StrategyConfigInput: {
            /** Id */
            id: string;
            /** Version */
            version: string;
            /** Universe Filters */
            universe_filters?: components["schemas"]["StrategyUniverseFilterInput"][];
            /** Sub Strategies */
            sub_strategies: {
                [key: string]: components["schemas"]["StrategyBranchInput"];
            };
            /** Routes */
            routes: {
                [key: string]: string;
            };
            /** Macro Routes */
            macro_routes?: {
                [key: string]: string;
            } | null;
            /** Sentiment Routes */
            sentiment_routes?: {
                [key: string]: string;
            } | null;
            exposure_overlay?: components["schemas"]["StrategyExposureOverlayInput"] | null;
            etf_allocation?: components["schemas"]["StrategyEtfAllocationInput"] | null;
        };
        /** StrategyCreateRequest */
        StrategyCreateRequest: {
            /** Id */
            id: string;
            /** Yaml Content */
            yaml_content: string;
            /**
             * Is Active
             * @default true
             */
            is_active: boolean;
        };
        /** StrategyDetailResponse */
        StrategyDetailResponse: {
            metadata: components["schemas"]["StrategyMetadata"];
            /** Yaml Content */
            yaml_content: string;
            parsed_config: components["schemas"]["StrategyConfig"];
            /** Available Factors */
            available_factors: components["schemas"]["AvailableFactor"][];
            universe_filter_schema: components["schemas"]["UniverseFilterSchema"];
        };
        /** StrategyEtfAllocationInput */
        StrategyEtfAllocationInput: {
            /**
             * Mode
             * @enum {string}
             */
            mode: "inverse_vol_rp" | "equal_weight";
            /** Symbols */
            symbols: string[];
            /**
             * Vol Window Days
             * @default 60
             */
            vol_window_days: number;
            /**
             * Max Weight
             * @default 0.5
             */
            max_weight: number;
            /**
             * Rebalance Deadband
             * @default 0.05
             */
            rebalance_deadband: number;
        };
        /** StrategyExposureOverlayInput */
        StrategyExposureOverlayInput: {
            /**
             * Mode
             * @enum {string}
             */
            mode: "vol_prop" | "vol_slot";
            /** Target Vol */
            target_vol: number;
            /**
             * Min Exposure
             * @default 0.2
             */
            min_exposure: number;
            /**
             * Defensive Cap
             * @default 1
             */
            defensive_cap: number;
            /**
             * Deadband
             * @default 0.15
             */
            deadband: number;
            /**
             * Min Slots
             * @default 1
             */
            min_slots: number;
            /**
             * Reentry Cooldown Days
             * @default 10
             */
            reentry_cooldown_days: number;
        };
        /** StrategyFactorInput */
        StrategyFactorInput: {
            /** Id */
            id: string;
            /** Weight */
            weight: number;
            /** Direction */
            direction?: ("asc" | "desc") | null;
        };
        /** StrategyMetadata */
        StrategyMetadata: {
            /** Archived At */
            archived_at?: string | null;
            /** Record Revision */
            record_revision?: number | null;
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
            /** Updated At */
            updated_at?: string | null;
        };
        /** StrategyMutationResponse */
        StrategyMutationResponse: {
            metadata: components["schemas"]["StrategyMetadata"];
            /** Yaml Content */
            yaml_content: string;
            parsed_config: components["schemas"]["StrategyConfig"];
        };
        /** StrategyUniverseFilterInput */
        StrategyUniverseFilterInput: {
            /** Field */
            field: string;
            /**
             * Op
             * @enum {string}
             */
            op: "eq" | "ne" | "gt" | "gte" | "lt" | "lte" | "in" | "not_in";
            /** Value */
            value: boolean | string | number | string[];
        };
        /** StrategyUpdateRequest */
        StrategyUpdateRequest: {
            /** Yaml Content */
            yaml_content?: string | null;
            /** Is Active */
            is_active?: boolean | null;
        };
        /** StrategyUpdateResponse */
        StrategyUpdateResponse: {
            metadata: components["schemas"]["StrategyMetadata"];
        };
        /** StrategyValidateRequest */
        StrategyValidateRequest: {
            /** Yaml Content */
            yaml_content?: string | null;
            parsed_config?: components["schemas"]["StrategyConfigInput"] | null;
        };
        /** StrategyValidationError */
        StrategyValidationError: {
            /** Loc */
            loc: (string | number)[];
            /** Code */
            code: string;
            /** Message */
            message: string;
        };
        /** StrategyValidationResponse */
        StrategyValidationResponse: {
            /** Valid */
            valid: boolean;
            /** Content Hash */
            content_hash: string | null;
            parsed_config: components["schemas"]["StrategyConfig"] | null;
            /** Normalized Yaml */
            normalized_yaml: string | null;
            /** Errors */
            errors: components["schemas"]["StrategyValidationError"][];
        };
        /** SubStrategy */
        SubStrategy: {
            /** Top K */
            top_k: number;
            /** Sell Rank Buffer */
            sell_rank_buffer?: number | null;
            /** Max Position Weight */
            max_position_weight?: number | null;
            /** Max Industry Positions */
            max_industry_positions?: number | null;
            /** Exit Mode */
            exit_mode?: ("rank" | "rules") | null;
            /** Max Holding Days */
            max_holding_days?: number | null;
            /** Stop Loss Pct */
            stop_loss_pct?: number | null;
            /** Trailing Stop Activate Pct */
            trailing_stop_activate_pct?: number | null;
            /** Trailing Stop Drawdown Pct */
            trailing_stop_drawdown_pct?: number | null;
            /** Universe Filters */
            universe_filters?: components["schemas"]["UniverseFilter"][] | null;
            /** Factors */
            factors?: components["schemas"]["FactorWeight"][];
        };
        /** SyncCheckpointCounts */
        SyncCheckpointCounts: {
            /** Total */
            total: number;
            /** Done */
            done: number;
            /** Failed */
            failed: number;
            /** Pending */
            pending: number;
        };
        /** SyncCheckpointItem */
        SyncCheckpointItem: {
            /** Sync Scope */
            sync_scope: string;
            /** Partition Key */
            partition_key: string;
            /** Status */
            status: string;
            /** Rows Fetched */
            rows_fetched: number;
            /** Retry Count */
            retry_count: number;
            /** Error Message */
            error_message: string | null;
            /** Error Date */
            error_date?: string | null;
            /** Error Check */
            error_check?: string | null;
        };
        /** SyncPublication */
        SyncPublication: {
            /** Provider */
            provider: string;
            /** Status */
            status: string;
            /** Pit Mode */
            pit_mode: string | null;
            /** St Mode */
            st_mode: string | null;
            /** Mv Mode */
            mv_mode: string | null;
        } & {
            [key: string]: unknown;
        };
        /** SyncRepairRequest */
        SyncRepairRequest: {
            /** Expected Revision */
            expected_revision: number;
            /** Corrections */
            corrections?: components["schemas"]["MarketCorrectionRequest"][];
            /**
             * Skip Failed Stocks
             * @default false
             */
            skip_failed_stocks: boolean;
        };
        /** SyncReviewIssue */
        SyncReviewIssue: {
            /** Partition Key */
            partition_key: string;
            /** Error Message */
            error_message: string;
            /** Error Date */
            error_date: string | null;
            /** Error Check */
            error_check: string | null;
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
        /** TradeTotalsRequest */
        TradeTotalsRequest: {
            /** Observed Volume */
            observed_volume: number;
            /** Observed Amount */
            observed_amount: number;
            /** Volume */
            volume: number;
            /** Amount */
            amount: number;
        };
        /** TradingAccountCalibrateRequest */
        TradingAccountCalibrateRequest: {
            /**
             * As Of Date
             * Format: date
             */
            as_of_date: string;
            /**
             * Mode
             * @enum {string}
             */
            mode: "equity" | "cash";
            /** Target Value */
            target_value: number;
            /** Note */
            note?: string | null;
        };
        /** TradingAccountClaimTradesRequest */
        TradingAccountClaimTradesRequest: {
            /** Strategy Id */
            strategy_id?: string | null;
        };
        /** TradingAccountClaimTradesResponse */
        TradingAccountClaimTradesResponse: {
            /** Claimed Count */
            claimed_count: number;
            account: components["schemas"]["TradingAccountSummary"];
        };
        /** TradingAccountCreateRequest */
        TradingAccountCreateRequest: {
            /** Name */
            name: string;
            /** Initial Capital */
            initial_capital: number;
            /** Strategy Id */
            strategy_id?: string | null;
            /**
             * Include Fees
             * @default true
             */
            include_fees: boolean;
            /**
             * Is Default
             * @default false
             */
            is_default: boolean;
            /**
             * Claim Unassigned Trades
             * @default false
             */
            claim_unassigned_trades: boolean;
            /** Note */
            note?: string | null;
        };
        /** TradingAccountDeleteResponse */
        TradingAccountDeleteResponse: {
            /**
             * Deleted
             * @constant
             */
            deleted: true;
            /** Id */
            id: number;
        };
        /** TradingAccountResponse */
        TradingAccountResponse: {
            account: components["schemas"]["TradingAccountSummary"];
        };
        /** TradingAccountSummary */
        TradingAccountSummary: {
            /** Id */
            id: number;
            /** Name */
            name: string;
            /** Initial Capital */
            initial_capital: number;
            /** Strategy Id */
            strategy_id?: string | null;
            /** Include Fees */
            include_fees: boolean;
            /** Is Default */
            is_default: boolean;
            /** Note */
            note?: string | null;
            /** Created At */
            created_at: string;
            /** Updated At */
            updated_at: string;
            /** As Of Date */
            as_of_date?: string | null;
            /**
             * Net Deposits
             * @default 0
             */
            net_deposits: number;
            /**
             * Net Capital
             * @default 0
             */
            net_capital: number;
            /**
             * Calibration Total
             * @default 0
             */
            calibration_total: number;
            /** Last Calibration Date */
            last_calibration_date?: string | null;
            /** Current Equity */
            current_equity: number;
            /** Current Cash */
            current_cash: number;
            /** Current Market Value */
            current_market_value: number;
            /** Current Exposure */
            current_exposure: number;
            /** Total Pnl */
            total_pnl: number;
            /** Total Return */
            total_return: number;
            /**
             * Open Trades Count
             * @default 0
             */
            open_trades_count: number;
            /**
             * Total Trades Count
             * @default 0
             */
            total_trades_count: number;
        };
        /** TradingAccountUpdateRequest */
        TradingAccountUpdateRequest: {
            /** Name */
            name?: string | null;
            /** Initial Capital */
            initial_capital?: number | null;
            /** Strategy Id */
            strategy_id?: string | null;
            /** Include Fees */
            include_fees?: boolean | null;
            /** Is Default */
            is_default?: boolean | null;
            /** Note */
            note?: string | null;
        };
        /** TradingAccountsResponse */
        TradingAccountsResponse: {
            /** Items */
            items: components["schemas"]["TradingAccountSummary"][];
            /**
             * Unassigned Trades Count
             * @default 0
             */
            unassigned_trades_count: number;
            /**
             * Unassigned Open Trades Count
             * @default 0
             */
            unassigned_open_trades_count: number;
        };
        /** UniverseFilter */
        UniverseFilter: {
            /** Field */
            field: string;
            /**
             * Op
             * @enum {string}
             */
            op: "eq" | "ne" | "gt" | "gte" | "lt" | "lte" | "in" | "not_in";
            /** Value */
            value: boolean | string | number | string[];
        };
        /** UniverseFilterSchema */
        UniverseFilterSchema: {
            /** Boolean Fields */
            boolean_fields: string[];
            /** Text Fields */
            text_fields: string[];
            /** Numeric Fields */
            numeric_fields: string[];
            /** Operators */
            operators: string[];
            /** Units */
            units: {
                [key: string]: string;
            };
            /** Boards */
            boards: string[];
        };
        /** WorkspaceBackupPreview */
        WorkspaceBackupPreview: {
            /** File Name */
            file_name: string;
            /** Preview Token */
            preview_token: string;
            /** Created At */
            created_at: string;
            /** Format Version */
            format_version: number;
            /** Database Version */
            database_version: number;
            /** Start Date */
            start_date: string | null;
            /** End Date */
            end_date: string | null;
            /** File Count */
            file_count: number;
            /** Size Bytes */
            size_bytes: number;
            /** Strategies */
            strategies: number;
            /** Backtests */
            backtests: number;
            /** Journal Trades */
            journal_trades: number;
        };
        /** WorkspaceRestored */
        WorkspaceRestored: {
            /** Folder Name */
            folder_name: string;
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
    listMarketVersions: {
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
                    "application/json": components["schemas"]["MarketVersions"];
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
            /** @description Forbidden request */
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
    cleanupMarketVersions: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PreviewConfirmation"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MarketCleanup"];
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
            /** @description Forbidden request */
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
    exportWorkspaceBackup: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BackupPath"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceBackupPreview"];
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
            /** @description Forbidden request */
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
    previewWorkspaceBackup: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BackupPath"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceBackupPreview"];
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
            /** @description Forbidden request */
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
    restoreWorkspaceBackup: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RestoreRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceRestored"];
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
    listDataSyncRuns: {
        parameters: {
            query?: {
                status?: string | null;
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
                    "application/json": components["schemas"]["DataSyncRunsResponse"];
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
            /** @description Forbidden request */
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
    getDataSyncRun: {
        parameters: {
            query?: {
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
                    "application/json": components["schemas"]["DataSyncRunDetailResponse"];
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
            /** @description Forbidden request */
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
    deleteDataSyncRun: {
        parameters: {
            query: {
                expected_revision: number;
                discard_review?: boolean;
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
                    "application/json": components["schemas"]["DataSyncRunDeleteResponse"];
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
            query?: {
                archived?: boolean;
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
            /** @description Forbidden request */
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
    createStrategy: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StrategyCreateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StrategyMutationResponse"];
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
            /** @description Forbidden request */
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
    getStrategyDetail: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                strategy_id: string;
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
                    "application/json": components["schemas"]["StrategyDetailResponse"];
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
            /** @description Forbidden request */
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
    updateStrategy: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                strategy_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StrategyUpdateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StrategyUpdateResponse"];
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
            /** @description Forbidden request */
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
    deleteStrategy: {
        parameters: {
            query: {
                expected_revision: number;
                expected_content_hash: string;
            };
            header?: never;
            path: {
                strategy_id: string;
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
                    "application/json": components["schemas"]["PurgeResponse"];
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
            /** @description Forbidden request */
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
    validateStrategy: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StrategyValidateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StrategyValidationResponse"];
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
            /** @description Forbidden request */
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
    setStrategyArchive: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                strategy_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StrategyArchiveRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ArchiveResponse"];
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
            query?: {
                account_id?: number | null;
                account_capital?: number | null;
            };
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
            /** @description Forbidden request */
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
    updateScreeningCandidate: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                snapshot_id: number;
                ts_code: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ScreeningCandidatePatchRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CandidateUpdateResponse"];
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
            /** @description Forbidden request */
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
    listTradingAccounts: {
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
                    "application/json": components["schemas"]["TradingAccountsResponse"];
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
            /** @description Forbidden request */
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
    createTradingAccount: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TradingAccountCreateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TradingAccountResponse"];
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
            /** @description Forbidden request */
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
    deleteTradingAccount: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                account_id: number;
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
                    "application/json": components["schemas"]["TradingAccountDeleteResponse"];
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
            /** @description Forbidden request */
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
    updateTradingAccount: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                account_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TradingAccountUpdateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TradingAccountResponse"];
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
            /** @description Forbidden request */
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
    listAccountCashFlows: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                account_id: number;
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
                    "application/json": components["schemas"]["AccountCashFlowsResponse"];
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
            /** @description Forbidden request */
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
    createAccountCashFlow: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                account_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AccountCashFlowCreateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AccountCashFlowMutationResponse"];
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
            /** @description Forbidden request */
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
    calibrateTradingAccount: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                account_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TradingAccountCalibrateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AccountCashFlowMutationResponse"];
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
            /** @description Forbidden request */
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
    deleteAccountCashFlow: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                account_id: number;
                flow_id: number;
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
                    "application/json": components["schemas"]["AccountCashFlowDeleteResponse"];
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
            /** @description Forbidden request */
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
    claimUnassignedTrades: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                account_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TradingAccountClaimTradesRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TradingAccountClaimTradesResponse"];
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
            /** @description Forbidden request */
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
    listJournalTrades: {
        parameters: {
            query?: {
                ts_code?: string | null;
                strategy_id?: string | null;
                status?: string;
                account_id?: number | null;
                regime?: string | null;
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
                    "application/json": components["schemas"]["JournalTradesResponse"];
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
            /** @description Forbidden request */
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
    createJournalTrade: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["JournalTradeCreateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JournalTradeResponse"];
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
            /** @description Forbidden request */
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
    getJournalPerformance: {
        parameters: {
            query?: {
                strategy_id?: string | null;
                account_id?: number | null;
                initial_capital?: number | null;
                benchmark?: "000300.SH" | "000985.CSI";
                include_fees?: boolean;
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
                    "application/json": components["schemas"]["JournalPerformanceResponse"];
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
            /** @description Forbidden request */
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
    batchCreateJournalTrades: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["JournalTradeBatchCreateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JournalTradeBatchCreateResponse"];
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
            /** @description Forbidden request */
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
    deleteJournalTrade: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                trade_id: number;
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
                    "application/json": components["schemas"]["JournalTradeDeleteResponse"];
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
            /** @description Forbidden request */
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
    updateJournalTrade: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                trade_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["JournalTradePatchRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JournalTradeResponse"];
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
            /** @description Forbidden request */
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
    partialCloseJournalTrade: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                trade_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["JournalTradePartialCloseRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JournalTradePartialCloseResponse"];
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
            /** @description Forbidden request */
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
    listStockDirectory: {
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
                    "application/json": components["schemas"]["StockDirectoryResponse"];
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
            /** @description Forbidden request */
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
    getStockDailyRecords: {
        parameters: {
            query: {
                start: string;
                end: string;
            };
            header?: never;
            path: {
                ts_code: string;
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
                    "application/json": components["schemas"]["StockDailyRecordsResponse"];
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
            /** @description Forbidden request */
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
    getStockBars: {
        parameters: {
            query?: {
                start?: string | null;
                end?: string | null;
                limit?: number;
                adjust?: "qfq" | "hfq" | "none";
            };
            header?: never;
            path: {
                ts_code: string;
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
                    "application/json": components["schemas"]["StockBarsResponse"];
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
            /** @description Forbidden request */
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
    getStockAttribution: {
        parameters: {
            query?: {
                snapshot_id?: number | null;
                strategy_id?: string | null;
                trade_date?: string | null;
            };
            header?: never;
            path: {
                ts_code: string;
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
                    "application/json": components["schemas"]["StockAttributionResponse"];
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
            /** @description Forbidden request */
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
                archived?: boolean;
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
    deleteBacktest: {
        parameters: {
            query: {
                expected_revision: number;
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
                    "application/json": components["schemas"]["PurgeResponse"];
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
            /** @description Forbidden request */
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
    setBacktestArchive: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ArchiveRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ArchiveResponse"];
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
            /** @description Forbidden request */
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
