import type { components } from '../../shared/api-types';

export type StockEntry = components['schemas']['StockDirectoryItem'];
type IndexedStock = { stock: StockEntry; name: string; initials: string; spelling: string };

export const STOCK_CODE = /^\d{6}\.(SH|SZ|BJ)$/;

export function stockQuery(value: string): string {
  const text = value.normalize('NFKC').replace(/\s+/g, '').toUpperCase();
  // Explicit exchange prefixes are unambiguous; never invent one for six digits.
  return text.replace(/^(SH|SZ|BJ)\.?([0-9]{6})$/, '$2.$1');
}

export function indexStocks(items: StockEntry[]): IndexedStock[] {
  const seen = new Set<string>();
  const index: IndexedStock[] = [];
  for (const stock of items) {
    if (!STOCK_CODE.test(stock.ts_code) || seen.has(stock.ts_code)) continue;
    seen.add(stock.ts_code);
    index.push({ stock, name: stockQuery(stock.name), initials: '', spelling: '' });
  }
  return index;
}

// Only alphabetic input needs the dictionary. Yield between small batches and cache
// the result for this directory revision instead of transliterating each keystroke.
export async function indexPinyin(entries: IndexedStock[], signal?: AbortSignal): Promise<IndexedStock[]> {
  if (!entries.length) return [];
  const { pinyin } = await import('pinyin-pro');
  const index: IndexedStock[] = [];
  let start = performance.now();
  for (const { stock, name } of entries) {
    signal?.throwIfAborted();
    const syllables = pinyin(name, { type: 'array', toneType: 'none', nonZh: 'spaced', v: true });
    index.push({
      stock, name,
      initials: syllables.map((word) => word[0]).join('').toUpperCase(),
      spelling: syllables.join('').toUpperCase(),
    });
    if (performance.now() - start >= 6) {
      await new Promise<void>((resolve) => setTimeout(resolve, 0));
      start = performance.now();
    }
  }
  return index;
}

// Input order is stable by ts_code. Keep only the visible candidates per rank;
// a long prefix should not require sorting the entire directory on every key.
export function matchStocks(index: IndexedStock[], input: string, limit = 8): StockEntry[] {
  const query = stockQuery(input);
  if (!query) return [];
  const byRank: StockEntry[][] = [[], [], [], [], [], []];
  const numeric = /^\d+$/.test(query);
  for (const { stock, name, initials, spelling } of index) {
    let rank = -1;
    if (stock.ts_code === query || (query.length === 6 && stock.ts_code.startsWith(query))) rank = 0;
    else if (stock.ts_code.startsWith(query)) rank = 1;
    else if (!numeric) {
      if (name === query) rank = 0;
      else if (initials === query || spelling === query) rank = 2;
      else if (name.startsWith(query)) rank = 3;
      else if (initials.startsWith(query) || spelling.startsWith(query)) rank = 4;
      else if (name.includes(query) || initials.includes(query) || spelling.includes(query)) rank = 5;
    }
    const bucket = byRank[rank];
    if (bucket && bucket.length < limit) bucket.push(stock);
  }
  return byRank.flat().slice(0, limit);
}
