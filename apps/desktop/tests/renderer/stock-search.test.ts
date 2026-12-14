import { describe, expect, it } from 'vitest';
import { indexPinyin, indexStocks, matchStocks, stockQuery } from '../../src/renderer/lib/stock-search';

describe('local stock directory', () => {
  it('preserves leading zeros, full-width input, multi-tone words and collisions', async () => {
    const index = await indexPinyin(indexStocks([
      { ts_code: '000001.SZ', name: '平安银行', is_delisted: false },
      { ts_code: '600000.SH', name: '重庆银行', is_delisted: false },
      { ts_code: '600000.SZ', name: '重庆银行', is_delisted: true },
      { ts_code: '600000.SH', name: '重复', is_delisted: false },
      { ts_code: 'bad', name: '无效', is_delisted: false },
    ]));
    expect(stockQuery(' ０００００１．ｓｚ ')).toBe('000001.SZ');
    expect(stockQuery(' sz.000001 ')).toBe('000001.SZ');
    expect(matchStocks(index, '00000').map((item) => item.ts_code)).toEqual(['000001.SZ']);
    for (const input of ['600000', 'cqyh', 'ChongQingYinHang', '重庆银行', '庆银']) {
      expect(matchStocks(index, input).map((item) => item.ts_code)).toEqual(['600000.SH', '600000.SZ']);
    }
    expect(matchStocks(index, '银行')).toHaveLength(3);
    expect(matchStocks(index, ' ')).toEqual([]);
    expect(matchStocks(index, '重复')).toEqual([]);
    expect(matchStocks(index, '无效')).toEqual([]);
  });

  it('keeps exact matches ahead of prefixes and substrings, even after limiting', async () => {
    const index = await indexPinyin(indexStocks(['东方集团', '新东方', '东方'].map((name, i) => ({
      ts_code: '60000' + i + '.SH', name, is_delisted: false,
    }))));
    expect(matchStocks(index, '东方', 2).map((item) => item.name)).toEqual(['东方', '东方集团']);
  });
});
