import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Search } from 'lucide-react';
import { requireApiData } from '../lib/api-client';
import { indexPinyin, indexStocks, matchStocks, STOCK_CODE, stockQuery } from '../lib/stock-search';

type Props = {
  value: string;
  onChange: (text: string) => void;
  onSelect: (code: string) => void;
  disabled: boolean;
  queryLabel?: string;
  mode: 'detail' | 'filter' | 'entry';
};

export function StockPicker({ value, onChange, onSelect, disabled, mode, queryLabel = '查询个股' }: Props) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [composing, setComposing] = useState(false);
  const [active, setActive] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState<string | null>(null);
  const query = stockQuery(value);
  const direct = STOCK_CODE.test(query);
  const searching = !disabled && !composing && !direct && (open || submitted === query) && query !== '';
  const directory = useQuery({
    queryKey: ['stock-directory'],
    queryFn: async ({ signal }) => {
      const { items } = await requireApiData(window.tideseeker.api.listStockDirectory());
      signal.throwIfAborted();
      return indexStocks(items);
    },
    enabled: searching,
    staleTime: 60_000,
    retry: false,
  });
  const needsPinyin = searching && /[A-Z]/.test(query);
  const aliases = useQuery({
    queryKey: ['stock-directory', 'pinyin', directory.dataUpdatedAt],
    queryFn: ({ signal }) => indexPinyin(directory.data ?? [], signal),
    enabled: needsPinyin && directory.isSuccess && !directory.isFetching,
    staleTime: Infinity,
    retry: false,
  });
  const index = needsPinyin ? aliases.data : directory.data;
  const loading = directory.isFetching || (needsPinyin && directory.isSuccess && (aliases.isPending || aliases.isFetching));
  const failed = directory.isError || (needsPinyin && aliases.isError);
  const matches = useMemo(() => (
    searching && index && !loading && !failed ? matchStocks(index, query) : []
  ), [searching, index, loading, failed, query]);
  const highlighted = matches.findIndex((stock) => stock.ts_code === active);
  const visible = open && searching && matches.length > 0;

  function close() {
    setActive(null);
    setSubmitted(null);
    setOpen(false);
  }
  function select(code: string) {
    close();
    onSelect(code);
  }
  function confirm() {
    if (disabled || composing) return;
    if (direct) return select(query);
    if (visible && highlighted >= 0 && active) return select(active);
    input.current?.focus();
    setOpen(true);
    setSubmitted(query);
    if (directory.isError && query) void directory.refetch();
    else if (needsPinyin && aliases.isError) void aliases.refetch();
  }

  // A quick Enter before the first index is ready is an intent for this query
  // only. Typing or dismissal cancels it; never pick an ambiguous hit.
  useEffect(() => {
    if (disabled || composing) {
      setSubmitted(null);
      setOpen(false);
      return;
    }
    if (!searching || submitted !== query || loading) return;
    setSubmitted(null);
    if (matches.length === 1 && matches[0]) {
      setOpen(false);
      setActive(null);
      onSelect(matches[0].ts_code);
    }
  }, [composing, loading, disabled, matches, onSelect, query, searching, submitted]);

  useEffect(() => {
    if (visible && highlighted >= 0) {
      document.getElementById(`${id}-${highlighted}`)?.scrollIntoView?.({ block: 'nearest' });
    }
  }, [highlighted, id, visible]);

  function handleKey(event: React.KeyboardEvent<HTMLInputElement>) {
    if (composing || event.nativeEvent.isComposing || event.keyCode === 229) return;
    if (event.key === 'Enter') {
      event.preventDefault();
      confirm();
    } else if (event.key === 'Escape' && open) {
      event.preventDefault();
      event.stopPropagation();
      close();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      setOpen(true);
      setSubmitted(null);
      if (!matches.length) return;
      const next = event.key === 'ArrowDown' ? highlighted + 1 : highlighted < 0 ? -1 : highlighted - 1;
      setActive(matches[(next + matches.length) % matches.length]?.ts_code ?? null);
    }
  }

  const status = loading ? '正在读取本地证券目录…'
    : failed ? '目录读取失败。按回车重试，或输入完整代码。'
    : !directory.data?.length ? '暂无证券目录，请先同步数据或输入完整代码。'
    : !matches.length ? '本地目录未找到匹配证券，请换个关键词。'
    : '请用 ↑ ↓ 选择证券，按回车确认。';

  return (
    <>
      <div className={mode === 'entry' ? 'relative min-w-0' : 'relative min-w-[220px] max-w-lg flex-1'}>
        <label className="field-label" htmlFor={id}>
          {mode === 'detail' ? '搜索个股' : '证券代码'}
          <input
            id={id} ref={input} className="field-input" role="combobox" autoComplete="off"
            aria-autocomplete="list" aria-expanded={visible} aria-controls={visible ? id + '-list' : undefined}
            aria-activedescendant={visible && highlighted >= 0 ? `${id}-${highlighted}` : undefined}
            placeholder="代码、名称或拼音" value={value} disabled={disabled} required={mode === 'entry'}
            onChange={(event) => {
              setActive(null);
              setSubmitted(null);
              setOpen(true);
              onChange(event.target.value);
            }}
            onCompositionStart={() => { setComposing(true); setSubmitted(null); }}
            onCompositionEnd={() => { setComposing(false); setOpen(true); }}
            onFocus={() => setOpen(true)}
            onBlur={() => {
              if (mode !== 'detail' && /^\d{6}$/.test(query) && matches.length === 1 && matches[0]) {
                select(matches[0].ts_code);
              } else if (mode !== 'detail' && /^\d{6}$/.test(query) && searching && loading) {
                // Tabbing out with an exact six-digit code can beat the initial read.
                setOpen(false);
                setSubmitted(query);
              } else close();
            }}
            onKeyDown={handleKey}
          />
        </label>
        {open && searching && (
          <div className="absolute left-0 top-full z-30 mt-1 w-full min-w-[250px] rounded-xl border border-line bg-panel p-1 shadow-panel">
            {visible && (
              <ul id={id + '-list'} role="listbox" aria-label="匹配证券" className="max-h-56 overflow-y-auto">
                {matches.map((stock, i) => (
                  <li
                    id={`${id}-${i}`} key={stock.ts_code} role="option" aria-selected={highlighted === i}
                    className={`flex cursor-pointer items-center gap-2 rounded-lg px-3 py-2 text-sm hover:bg-tide-soft ${highlighted === i ? 'bg-tide-soft' : ''}`}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => select(stock.ts_code)}
                  >
                    <span className="min-w-0 flex-1 truncate text-ink">{stock.name || '暂无名称'}</span>
                    {stock.is_delisted && <span className="text-xs text-warning-ink">已退市</span>}
                    <span className="font-mono text-xs text-secondary">{stock.ts_code}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="px-3 py-2 text-xs text-muted" role="status">{status}</p>
          </div>
        )}
      </div>
      {mode === 'detail' && (
        <button className="button-primary" type="button" disabled={disabled || !query || composing}
          onMouseDown={(event) => event.preventDefault()} onClick={confirm}>
          <Search size={15} aria-hidden="true" />{queryLabel}
        </button>
      )}
    </>
  );
}
