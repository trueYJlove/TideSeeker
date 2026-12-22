import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { parseMarketCorrections, SyncRepairPanel } from '../../src/renderer/pages/JournalDataCenter/SyncRepairPanel';

afterEach(cleanup);

const correction = {
  ts_code: '000981.SZ', trade_date: '2022-02-25', kind: 'ex_reference',
  previous_close: 3.5, reference_price: 2.1,
  source_url: 'https://static.cninfo.com.cn/example.pdf',
};

it('imports and previews evidence before requesting a targeted repair', async () => {
  const submit = vi.fn();
  render(<SyncRepairPanel disabled={false} failed={7} onSubmit={submit} />);
  const file = new File(['{}'], 'repair.json', { type: 'application/json' });
  Object.defineProperty(file, 'text', { value: async () => JSON.stringify([correction]) });
  fireEvent.change(screen.getByLabelText('导入行情更正 JSON'), { target: { files: [file] } });
  expect(await screen.findByText(/000981.SZ · 2022-02-25/)).toBeTruthy();
  expect(submit).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '应用更正并重试' }));
  expect(submit).toHaveBeenCalledExactlyOnceWith([correction]);
});

it('never ships unknown or duplicate fields and rejects insecure source links', () => {
  expect(() => parseMarketCorrections(JSON.stringify([{ ...correction, force: true }]))).toThrow();
  expect(() => parseMarketCorrections(JSON.stringify([correction, correction]))).toThrow();
  expect(() => parseMarketCorrections(JSON.stringify([{ ...correction, source_url: 'file:///tmp/example' }]))).toThrow();
});

it('shows and triggers skip-failed-stocks publish only when enabled', () => {
  const submit = vi.fn();
  const skip = vi.fn();
  const { rerender } = render(<SyncRepairPanel disabled={false} failed={4} onSubmit={submit} />);
  expect(screen.queryByRole('button', { name: '跳过异常个股并发布' })).toBeNull();
  rerender(<SyncRepairPanel disabled={false} failed={4} onSubmit={submit} canSkipPublish onSkipPublish={skip} />);
  fireEvent.click(screen.getByRole('button', { name: '跳过异常个股并发布' }));
  expect(skip).toHaveBeenCalledOnce();
  expect(submit).not.toHaveBeenCalled();
});
