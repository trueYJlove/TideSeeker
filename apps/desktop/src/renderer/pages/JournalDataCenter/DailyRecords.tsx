import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import type { components } from '../../../shared/api-types';
import { formatNullableNumber } from '../../../shared/formatters';
import { StockPicker } from '../../components/StockPicker';
import { ApiRequestError, requireApiData } from '../../lib/api-client';

type DailyRecord = components['schemas']['DailyRecord'];
type Result = components['schemas']['StockDailyRecordsResponse'];
type Filter = 'ALL' | 'MISSING' | 'SUSPENSION_FLAG';

const PAGE_SIZE = 12;
const DAY_MS = 86_400_000;
const statuses: Record<DailyRecord['status'], string> = {
  RECORDED: '已入库', SUSPENSION_FLAG: '停牌标记', MISSING: '交易日无记录',
  NON_TRADING: '非交易日', CALENDAR_UNKNOWN: '日历未确认', NOT_LISTED: '尚未上市',
  DELISTED: '已退市', LISTING_UNKNOWN: '上市状态未知', PENDING: '当日或未来未入库',
};
const fields = [
  ['open', '开盘'], ['high', '最高'], ['low', '最低'], ['close', '收盘'],
  ['volume', '成交量（股）'], ['amount', '成交额（元）'], ['total_mv', '总市值（元）'],
] as const;

function RecordsTable({ result }: { result: Result }) {
  const [filter, setFilter] = useState<Filter>('ALL');
  const [page, setPage] = useState(0);
  const { items } = result;
  const missing = items.filter((row) => row.status === 'MISSING');
  const flagged = items.filter((row) => row.status === 'SUSPENSION_FLAG');
  const views = { ALL: items, MISSING: missing, SUSPENSION_FLAG: flagged };
  const visible = views[filter];
  const offset = page * PAGE_SIZE;
  const rows = visible.slice(offset, offset + PAGE_SIZE);

  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <p role="status" className="mr-auto text-xs text-muted">
          <strong className="mr-2 text-sm text-ink">{result.name} {result.ts_code}</strong>
          已入库 {items.filter((row) => row.bar !== null).length} 日（含停牌标记）
        </p>
        <div className="segmented" role="group" aria-label="按日线状态筛选">
          {(['ALL', 'MISSING', 'SUSPENSION_FLAG'] as const).map((key) => (
            <button key={key} type="button" aria-pressed={filter === key}
              className={`segmented-btn ${filter === key ? 'segmented-btn-active' : ''}`}
              onClick={() => { setFilter(key); setPage(0); }}>
              {key === 'ALL' ? '全部' : statuses[key]} {views[key].length}
            </button>
          ))}
        </div>
        {visible.length > PAGE_SIZE && (
          <nav aria-label="日线明细分页" className="flex items-center gap-1 text-xs tabular-nums text-secondary">
            <button type="button" className="icon-button" disabled={!offset} aria-label="上一页"
              onClick={() => setPage(page - 1)}><ChevronLeft size={15} /></button>
            <span>{offset + 1}–{offset + rows.length} / {visible.length}</span>
            <button type="button" className="icon-button" disabled={offset + rows.length >= visible.length} aria-label="下一页"
              onClick={() => setPage(page + 1)}><ChevronRight size={15} /></button>
          </nav>
        )}
      </div>
      {flagged.length > 0 && <p className="text-xs leading-5 text-secondary">“停牌标记”含引擎补齐的记录，价格可能沿用前值，不代表当日成交或已核实停牌。</p>}
      {items.some((row) => row.status === 'CALENDAR_UNKNOWN') && (
        <p className="text-xs leading-5 text-secondary">本地日历只列交易日，未确认的日期可能是节假日或缺少日历，不计入行情缺口。</p>
      )}
      {!rows.length ? <p className="py-4 text-center text-sm text-muted">所选区间没有符合筛选条件的日期。</p> : (
        <div className="overflow-x-auto rounded-xl border border-line">
          <table aria-label="本地日线明细" className="w-full whitespace-nowrap text-right text-xs tabular-nums">
            <thead className="bg-surface text-muted">
              <tr>
                <th scope="col" className="px-3 py-2.5 text-left">日期</th>
                <th scope="col" className="px-3 py-2.5 text-left">状态</th>
                {fields.map(([key, title]) => <th scope="col" key={key} className="px-3 py-2.5">{title}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map(({ date, status, bar }) => (
                <tr key={date} className={`border-t border-line hover:bg-surface ${status === 'RECORDED' ? 'text-ink' : 'text-muted'}`}>
                  <th scope="row" className="px-3 py-2.5 text-left font-medium">{date}</th>
                  <td className="px-3 py-2.5 text-left">
                    <span className={status === 'MISSING' ? 'font-medium text-warning' : status === 'SUSPENSION_FLAG' ? 'text-tide-ink' : ''}>{statuses[status]}</span>
                  </td>
                  {fields.map(([key]) => <td key={key} className="px-3 py-2.5" title={bar?.[key]?.toString()}>{formatNullableNumber(bar?.[key], 4)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function describeError(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.apiError.code === 'RESOURCE_NOT_FOUND') return '本地目录及所选区间均未找到这只股票，请核对代码或先同步。';
    if (error.apiError.code === 'INVALID_ARGUMENT') return '请核对 A 股代码和查询日期。';
  }
  return '暂时无法读取本地日线，请检查引擎状态或稍后重试。';
}

export function DailyRecords({ bounds, ready }: {
  bounds: components['schemas']['DailyBarsCoverage'];
  ready: boolean;
}) {
  const [end, setEnd] = useState(bounds.end ?? '');
  const [start, setStart] = useState(() => {
    if (!bounds.end) return '';
    const recent = new Date(Date.parse(bounds.end) - 29 * DAY_MS).toISOString().slice(0, 10);
    return bounds.start && bounds.start > recent ? bounds.start : recent;
  });
  const [input, setInput] = useState('');
  const [code, setCode] = useState('');
  const error = !start || !end ? '请选择完整的查询日期。'
    : start > end ? '开始日期不能晚于结束日期。'
    : Date.parse(end) - Date.parse(start) >= 3660 * DAY_MS ? '每次最多查询 3,660 个自然日，请缩小区间。'
    : null;
  const query = useQuery({
    // Share the stock-bars prefix so a successful sync invalidates open results.
    queryKey: ['stock-bars', 'daily-records', code, start, end],
    queryFn: () => requireApiData(window.tideseeker.api.getStockDailyRecords(code, { start, end })),
    enabled: ready && Boolean(code) && !error,
    retry: false,
    gcTime: 0,
  });

  function selectStock(next: string) {
    setInput(next);
    setCode(next);
    if (next === code && !error && ready && !query.isFetching) void query.refetch();
  }

  return (
    <section id="daily-records" aria-label="日线明细" className="mt-4 space-y-3 border-t border-line pt-4">
      <div className="flex flex-wrap items-baseline gap-2">
        <h3 className="text-sm font-semibold text-ink">日线明细</h3>
        <p className="text-xs text-muted">按自然日倒序查看本地记录，价格不复权。查询不会发起同步。</p>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <label className="field-label">起始日期
          <input className="field-input" type="date" value={start} disabled={!ready}
            onChange={(event) => { setStart(event.target.value); setCode(''); }} />
        </label>
        <label className="field-label">截止日期
          <input className="field-input" type="date" value={end} disabled={!ready}
            onChange={(event) => { setEnd(event.target.value); setCode(''); }} />
        </label>
        <StockPicker mode="detail" queryLabel="查询日线" value={input} disabled={!ready}
          onChange={(text) => { setInput(text); setCode(''); }} onSelect={selectStock} />
      </div>
      {error ? <p role="alert" className="text-xs text-warning">{error}</p>
        : !code || !ready ? null
        : query.isFetching ? <p role="status" className="text-sm text-muted">读取本地日线…</p>
        : query.error ? <p role="alert" className="text-sm text-warning">{describeError(query.error)}</p>
        : query.data && <RecordsTable result={query.data} />}
    </section>
  );
}
