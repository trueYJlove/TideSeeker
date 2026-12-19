"""Tushare Pro adapter using its HTTPS API directly."""

from datetime import date
from threading import Lock, local
from typing import cast

import httpx

from quant_engine.data.ashare_rules import is_a_share_code, is_st_name, normalize_code
from quant_engine.data.base import (
    INDICES,
    BaseDataProvider,
    Batch,
    DateRange,
    Partition,
    ProviderCapabilities,
    ProviderError,
    Row,
    TransientProviderError,
    Value,
    as_date,
    date_text,
    number,
    required_date,
    scaled,
)
from quant_engine.data.providers._rows import stock_row

_PRICES = ("open", "high", "low", "close", "pre_close")
_CONSOLIDATED = {"1", "4", "5", "11"}
_REVISION_ORDER: dict[str, int] = {"5": 0, "4": 1, "11": 2, "1": 3}


class TushareProProvider(BaseDataProvider):
    name = "tushare_pro"
    capabilities = ProviderCapabilities("by_date", 4, 180)

    def __init__(self, token: str) -> None:
        super().__init__()
        if not token.strip():
            raise ValueError("TUSHARE_TOKEN is required")
        self._token = token
        self._local = local()
        self._clients: set[httpx.Client] = set()
        self._client_lock = Lock()
        self._reference: list[Row] | None = None

    def _get_client(self) -> httpx.Client:
        client = getattr(self._local, "client", None)
        if client is not None and not getattr(client, "is_closed", False):
            return cast("httpx.Client", client)
        created = httpx.Client(timeout=30.0, verify=True, trust_env=False)
        self._local.client = created
        with self._client_lock:
            self._clients.add(created)
        return created

    def _drop_thread_client(self) -> None:
        client = getattr(self._local, "client", None)
        self._local.client = None
        if client is None:
            return
        with self._client_lock:
            self._clients.discard(cast("httpx.Client", client))
        cast("httpx.Client", client).close()

    def _query(self, api: str, fields: str, **params: str) -> list[Row]:
        def fetch() -> list[Row]:
            client = self._get_client()
            try:
                response = client.post(
                    "https://api.tushare.pro",
                    follow_redirects=False,
                    json={
                        "api_name": api,
                        "token": self._token,
                        "params": params,
                        "fields": fields,
                    },
                )
            except (httpx.TransportError, RuntimeError) as error:
                self._drop_thread_client()
                raise TransientProviderError(
                    f"Tushare transport error for {api}", disconnected=False
                ) from error
            status = response.status_code
            if status == 429 or status >= 500:
                raise TransientProviderError(
                    f"Tushare HTTP {status} for {api}", limited=status == 429
                )
            if status >= 300:
                raise ProviderError(f"Tushare HTTP {status} for {api}")
            try:
                payload = response.json()
                if payload["code"] != 0:
                    message = str(payload.get("msg", "")).replace(
                        self._token, "[redacted]"
                    )
                    if any(
                        term in message.lower()
                        for term in ("每分钟", "频率", "too many requests")
                    ):
                        raise TransientProviderError(
                            f"Tushare rate limited {api}", limited=True
                        )
                    raise ProviderError(f"Tushare rejected {api}: {message}")
                data = payload["data"]
                columns = data["fields"]
                if not set(fields.split(",")).issubset(columns):
                    raise ProviderError(
                        f"Tushare {api} response omitted requested fields"
                    )
                return cast(
                    list[Row],
                    [dict(zip(columns, row, strict=True)) for row in data["items"]],
                )
            except (KeyError, TypeError, ValueError) as error:
                raise ProviderError(f"Malformed Tushare response for {api}") from error

        return self.request(fetch)

    def calendar(self, window: DateRange) -> tuple[date, ...]:
        self._reference = None
        rows = self._query(
            "trade_cal",
            "cal_date,is_open",
            exchange="SSE",
            is_open="1",
            start_date=window.history_start.strftime("%Y%m%d"),
            end_date=window.calendar_end.strftime("%Y%m%d"),
        )
        return tuple(
            sorted(
                {
                    required_date(row["cal_date"])
                    for row in rows
                    if str(row["is_open"]) == "1"
                }
            )
        )

    def _stocks(self) -> list[Row]:
        if self._reference is None:
            collected = [
                stock_row(
                    str(row["ts_code"]),
                    row["name"],
                    row["list_date"],
                    row["delist_date"],
                    row["industry"],
                )
                for status in ("L", "D", "P")
                for row in self._query(
                    "stock_basic",
                    "ts_code,name,list_date,delist_date,industry",
                    list_status=status,
                )
                if row["list_date"] and is_a_share_code(str(row["ts_code"]))
            ]
            self._reference = list(
                {str(row["ts_code"]): row for row in collected}.values()
            )
        return self._reference

    def partitions(
        self, window: DateRange, calendar: tuple[date, ...]
    ) -> list[Partition]:
        if not any(window.start <= day <= window.end for day in calendar):
            return [Partition("reference", "stocks")]
        sessions = [day for day in calendar if window.warmup_start <= day <= window.end]
        return [
            Partition("reference", "stocks"),
            *(Partition("market", day.isoformat()) for day in sessions),
            *(Partition("index", code) for code in INDICES),
            *(
                Partition("financial", str(row["ts_code"]))
                for row in self._stocks()
                if required_date(row["list_date"]) <= window.end
                and (as_date(row["delist_date"]) or date.max) >= window.start
            ),
        ]

    def _market(self, day: date) -> list[Row]:
        param = day.strftime("%Y%m%d")
        rows = self._query(
            "daily",
            "ts_code,trade_date,open,high,low,close,pre_close,vol,amount",
            trade_date=param,
        )
        if not rows:
            raise ProviderError(
                f"Tushare returned no market bars for trading day {day}"
            )
        basic = {
            str(row["ts_code"]): row
            for row in self._query(
                "daily_basic",
                "ts_code,turnover_rate,pe_ttm,total_mv,circ_mv",
                trade_date=param,
            )
        }
        factors = {
            str(row["ts_code"]): row["adj_factor"]
            for row in self._query(
                "adj_factor",
                "ts_code,adj_factor",
                trade_date=param,
            )
        }
        result: list[Row] = []
        for row in rows:
            code = str(row["ts_code"])
            if not is_a_share_code(code):
                continue
            indicators = basic.get(code, {})
            if number(factors.get(code)) is None:
                raise ProviderError(
                    f"Tushare omitted the adjustment factor for {code} on {day}"
                )
            result.append(
                {
                    **{col: number(row[col]) for col in _PRICES},
                    "ts_code": normalize_code(code),
                    "trade_date": date_text(row["trade_date"]),
                    "volume": scaled(row["vol"], 100),
                    "amount": scaled(row["amount"], 1000),
                    "adj_factor": number(factors.get(code)),
                    "pe_ttm": number(indicators.get("pe_ttm")),
                    "turnover_rate": number(indicators.get("turnover_rate")),
                    "total_mv": scaled(indicators.get("total_mv"), 10_000),
                    "circ_mv": scaled(indicators.get("circ_mv"), 10_000),
                    "is_suspended": False,
                    "is_st": None,
                }
            )
        return result

    def _financial(self, code: str, window: DateRange) -> Batch:
        params = {
            "ts_code": code,
            "start_date": window.history_start.strftime("%Y%m%d"),
            "end_date": window.end.strftime("%Y%m%d"),
        }
        balance = self._query(
            "balancesheet",
            "ann_date,f_ann_date,end_date,report_type,total_hldr_eqy_exc_min_int",
            **params,
        )
        equity: dict[tuple[Value, Value, Value], float | None] = {}
        for row in balance:
            if str(row["report_type"]) not in _CONSOLIDATED:
                continue
            ann = row["ann_date"] or row["f_ann_date"]
            key = (
                row["end_date"],
                ann,
                str(row["report_type"]),
            )
            value = number(row["total_hldr_eqy_exc_min_int"])
            if equity.setdefault(key, value) != value:
                raise ProviderError(
                    f"Conflicting Tushare balance disclosures for {code}"
                )
        income = self._query(
            "income",
            "ann_date,f_ann_date,end_date,report_type,n_income_attr_p",
            **params,
        )
        reports = [
            {
                "ts_code": code,
                "report_period": date_text(row["end_date"]),
                "ann_date": date_text(row["ann_date"] or row["f_ann_date"]),
                "revision_seq": _REVISION_ORDER[str(row["report_type"])],
                "net_profit_cum": number(row["n_income_attr_p"]),
                "equity_end": equity.get(
                    (
                        row["end_date"],
                        row["ann_date"] or row["f_ann_date"],
                        str(row["report_type"]),
                    )
                ),
            }
            for row in income
            if str(row["report_type"]) in _CONSOLIDATED
        ]
        intervals: list[Row] = [
            {
                "ts_code": code,
                "start_date": date_text(row["start_date"]),
                "end_date": date_text(row["end_date"]),
                "is_st": is_st_name(str(row["name"])),
            }
            for row in self._query(
                "namechange", "name,start_date,end_date", ts_code=code
            )
            if row["start_date"]
        ]
        return {"financial_reports": reports, "st_intervals": intervals}

    def fetch(self, partition: Partition, window: DateRange) -> Batch:
        if partition.scope == "reference":
            return {"stock_basic": self._stocks()}
        if partition.scope == "market":
            return {"daily_bars": self._market(date.fromisoformat(partition.key))}
        if partition.scope == "financial":
            return self._financial(partition.key, window)
        if partition.scope == "index":
            return {
                "index_daily": [
                    {
                        **{col: number(row[col]) for col in _PRICES[:-1]},
                        "index_code": partition.key,
                        "trade_date": date_text(row["trade_date"]),
                        "pct_chg": number(row["pct_chg"]),
                        "amount": scaled(row["amount"], 1000),
                    }
                    for row in self._query(
                        "index_daily",
                        "trade_date,open,high,low,close,pct_chg,amount",
                        ts_code=partition.key,
                        start_date=window.start.strftime("%Y%m%d"),
                        end_date=window.end.strftime("%Y%m%d"),
                    )
                ]
            }
        raise ProviderError(f"Unsupported Tushare partition: {partition}")

    def close(self) -> None:
        self._local.client = None
        with self._client_lock:
            clients = list(self._clients)
            self._clients.clear()
        for client in clients:
            client.close()
