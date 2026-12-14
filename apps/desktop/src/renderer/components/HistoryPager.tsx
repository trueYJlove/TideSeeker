import { ChevronLeft, ChevronRight } from 'lucide-react';

type Props = {
  label: '交易' | '快照';
  offset: number;
  limit: number;
  total: number | undefined;
  busy: boolean;
  onChange: (offset: number) => void;
};

// Keep a way back even when a later page fails to load.
export function HistoryPager({ label, offset, limit, total, busy, onChange }: Props) {
  if (!offset && (total ?? 0) <= limit) return null;
  return (
    <nav className="flex items-center gap-1 text-xs tabular-nums text-muted" aria-label={label + '分页'}>
      <button className="icon-button" type="button" aria-label={'上一页' + label}
        disabled={busy || !offset} onClick={() => onChange(Math.max(0, offset - limit))}>
        <ChevronLeft size={15} />
      </button>
      {total !== undefined && total > offset && <span>{offset + 1}–{Math.min(offset + limit, total)} / {total}</span>}
      <button className="icon-button" type="button" aria-label={'下一页' + label}
        disabled={busy || offset + limit >= (total ?? 0)} onClick={() => onChange(offset + limit)}>
        <ChevronRight size={15} />
      </button>
    </nav>
  );
}
