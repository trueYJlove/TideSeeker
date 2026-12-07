"""Optional bridge to the original China Securities Index series."""

from datetime import date

from quant_engine.data.base import (
    INDICES,
    BaseDataProvider,
    Batch,
    DateRange,
    Partition,
    ProviderCapabilities,
    ProviderError,
    date_text,
    number,
    required_date,
    scaled,
)
from quant_engine.data.providers._worker import AdapterWorker


class AKShareIndexProvider(BaseDataProvider):
    name = "akshare"
    capabilities = ProviderCapabilities("by_stock", 1, 30)

    def __init__(self, worker: AdapterWorker | None = None) -> None:
        super().__init__()
        self._worker = worker or AdapterWorker(self.name)

    def calendar(self, window: DateRange) -> tuple[date, ...]:
        rows = self.request(lambda: self._worker.query("calendar_trade_date_hist_sina"))
        return tuple(
            sorted(
                {
                    required_date(row["trade_date"])
                    for row in rows
                    if window.history_start
                    <= required_date(row["trade_date"])
                    <= window.calendar_end
                }
            )
        )

    def partitions(
        self, window: DateRange, calendar: tuple[date, ...]
    ) -> list[Partition]:
        if any(window.start <= day <= window.end for day in calendar):
            return [Partition("index", code) for code in INDICES]
        return []

    def fetch(self, partition: Partition, window: DateRange) -> Batch:
        if partition.scope != "index" or partition.key not in INDICES:
            raise ProviderError(f"Unsupported AKShare index partition: {partition}")
        symbol = partition.key.split(".")[0]
        rows = self.request(
            lambda: self._worker.query(
                "index_hist_csindex",
                symbol=symbol,
                start_date=window.start.strftime("%Y%m%d"),
                end_date=window.end.strftime("%Y%m%d"),
            )
        )
        if not rows or any(str(row["指数代码"]) != symbol for row in rows):
            raise ProviderError(
                f"CSI returned no matching index history for {partition.key}"
            )
        return {
            "index_daily": [
                {
                    "index_code": partition.key,
                    "trade_date": date_text(row["日期"]),
                    "open": number(row["开盘"]),
                    "high": number(row["最高"]),
                    "low": number(row["最低"]),
                    "close": number(row["收盘"]),
                    "pct_chg": number(row["涨跌幅"]),
                    "amount": scaled(row["成交金额"], 100_000_000),
                }
                for row in rows
            ]
        }

    def close(self) -> None:
        self._worker.close()

    def abort(self) -> None:
        self._abort_event.set()
        self._worker.terminate()
