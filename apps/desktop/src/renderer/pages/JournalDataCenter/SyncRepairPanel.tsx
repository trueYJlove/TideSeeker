import { useId, useRef, useState } from 'react';
import { Upload } from 'lucide-react';
import type { components } from '../../../shared/api-types';

type Correction = components['schemas']['MarketCorrectionRequest'];
const MAX_BYTES = 64 * 1024;
const MAX_RECORDS = 100;
const fieldNames = ['ts_code', 'trade_date', 'kind', 'previous_close', 'reference_price', 'source_url'];

export function parseMarketCorrections(text: string): Correction[] {
  const value: unknown = JSON.parse(text);
  if (!Array.isArray(value) || value.length < 1 || value.length > MAX_RECORDS) {
    throw new Error('更正文件必须包含 1 至 100 条记录。');
  }
  const seen = new Set<string>();
  return value.map((row: unknown, i: number): Correction => {
    if (typeof row !== 'object' || row === null || Array.isArray(row)
        || Object.keys(row).some((key) => !fieldNames.includes(key) && key !== 'totals')
        || !fieldNames.every((field) => Object.hasOwn(row, field))) {
      throw new Error(`第 ${i + 1} 条的字段不完整或包含未知字段。`);
    }
    const fields = row as Record<string, unknown>;
    const { ts_code, trade_date, kind, previous_close, reference_price, source_url } = fields;
    if (typeof ts_code !== 'string' || !/^\d{6}\.(SH|SZ|BJ)$/.test(ts_code)
        || typeof trade_date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(trade_date)
        || (kind !== 'suspension' && kind !== 'ex_reference' && kind !== 'trade_totals')
        || typeof previous_close !== 'number' || !Number.isFinite(previous_close) || previous_close <= 0
        || typeof reference_price !== 'number' || !Number.isFinite(reference_price) || reference_price <= 0
        || typeof source_url !== 'string' || source_url.length > 512 || !source_url.startsWith('https://')) {
      throw new Error(`第 ${i + 1} 条的股票、日期、价格或来源格式无效。`);
    }
    const key = `${ts_code}:${trade_date}`;
    if (seen.has(key)) throw new Error(`股票和日期重复：${ts_code} · ${trade_date}。`);
    seen.add(key);
    const base = { ts_code, trade_date, previous_close, reference_price, source_url };
    if (kind !== 'trade_totals') {
      if (fields.totals != null) throw new Error(`第 ${i + 1} 条不是成交量额更正。`);
      return { ...base, kind };
    }
    const totals = fields.totals as Record<string, unknown> | null;
    if (!totals || typeof totals !== 'object' || Array.isArray(totals)
        || Object.keys(totals).length !== 4
        || typeof totals.observed_amount !== 'number' || !Number.isFinite(totals.observed_amount)
        || totals.observed_amount < 0 || typeof totals.observed_volume !== 'number'
        || !Number.isSafeInteger(totals.observed_volume) || totals.observed_volume < 0
        || typeof totals.volume !== 'number' || !Number.isSafeInteger(totals.volume) || totals.volume <= 0
        || typeof totals.amount !== 'number' || !Number.isFinite(totals.amount) || totals.amount <= 0) {
      throw new Error(`第 ${i + 1} 条的原始及更正成交量额不完整。`);
    }
    return { ...base, kind, totals: {
      observed_volume: totals.observed_volume, observed_amount: totals.observed_amount,
      volume: totals.volume, amount: totals.amount,
    } };
  });
}

export function SyncRepairPanel({ disabled, failed, onSubmit, canSkipPublish = false, onSkipPublish }: {
  disabled: boolean;
  failed: number;
  onSubmit: (corrections: Correction[]) => void;
  canSkipPublish?: boolean;
  onSkipPublish?: () => void;
}) {
  const id = useId();
  const pendingRead = useRef(0);
  const [corrections, setCorrections] = useState<Correction[]>([]);
  const [fileName, setFileName] = useState('');
  const [error, setError] = useState('');
  const [importing, setImporting] = useState(false);

  async function load(file: File | undefined) {
    const readId = ++pendingRead.current;
    setCorrections([]);
    setFileName('');
    setError('');
    setImporting(false);
    if (!file) return;
    if (file.size > MAX_BYTES) {
      setError('文件大于 64 KB，请拆分后再导入。');
      return;
    }
    setImporting(true);
    try {
      const items = parseMarketCorrections(await file.text());
      if (readId !== pendingRead.current) return;
      setCorrections(items);
      setFileName(file.name);
    } catch (caught) {
      if (readId !== pendingRead.current) return;
      setError(caught instanceof SyntaxError ? '文件不是有效的 JSON。'
        : caught instanceof Error ? caught.message : '无法读取更正文件。');
    } finally {
      if (readId === pendingRead.current) setImporting(false);
    }
  }

  return (
    <section className="mb-3 space-y-2 rounded-lg border border-line bg-panel p-3 text-xs" aria-labelledby={id}>
      <h3 id={id} className="font-semibold text-ink">修复失败项</h3>
      <p className="text-muted">仅重试本次失败的 {failed} 项。更正记录须有公告或独立数据来源，重试结果只暂存，不会切换当前行情。</p>
      <label className="button-secondary button-sm relative inline-flex w-fit cursor-pointer focus-within:ring-2 focus-within:ring-tide">
        <Upload size={13} aria-hidden="true" /> 导入更正文件（可选）
        <input type="file" accept=".json,application/json" aria-label="导入行情更正 JSON"
          className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
          disabled={disabled}
          onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = '';
            void load(file);
          }} />
      </label>
      {importing && <p role="status" className="text-muted">正在读取更正文件…</p>}
      {error && <p role="alert" className="text-status-danger">{error}</p>}
      {corrections.length > 0 && <>
        <div className="flex items-center justify-between gap-2">
          <p className="min-w-0 break-all text-muted">{fileName} · {corrections.length} 条更正</p>
          <button type="button" className="button-secondary button-sm" disabled={disabled}
            onClick={() => void load(undefined)}>移除文件</button>
        </div>
        <ul className="max-h-32 overflow-auto rounded border border-line p-2 [overflow-wrap:anywhere]">
          {corrections.map((item) => <li key={`${item.ts_code}:${item.trade_date}`} className="py-1">
            <span className="font-medium">{item.ts_code} · {item.trade_date} · {item.kind === 'suspension' ? '停牌' : item.kind === 'trade_totals' ? '成交量 / 成交额' : '除权参考价'}</span>
            <span className="block text-muted">{item.totals
              ? `量 ${item.totals.observed_volume} → ${item.totals.volume} 股；额 ${item.totals.observed_amount} → ${item.totals.amount} 元`
              : `${item.previous_close} → ${item.reference_price}`} · {item.source_url}</span>
          </li>)}
        </ul>
      </>}
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="button-primary button-sm"
          disabled={disabled || importing || !!error}
          onClick={() => onSubmit(corrections)}>
          {corrections.length ? '应用更正并重试' : '仅重试失败项'}
        </button>
        {canSkipPublish && onSkipPublish && (
          <button type="button" className="button-secondary button-sm"
            disabled={disabled || importing}
            onClick={onSkipPublish}>
            跳过异常个股并发布
          </button>
        )}
      </div>
      {canSkipPublish && onSkipPublish && (
        <p className="text-muted">
          安全上限：≤ 20 只且 ≤ 1% 股票。点击后将直接复用已下载的其余分区发布入库，被跳过的 {failed} 只股票不会进入回测且保留审计记录。
        </p>
      )}
    </section>
  );
}
