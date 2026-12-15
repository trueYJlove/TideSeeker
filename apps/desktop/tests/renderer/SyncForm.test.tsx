import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { SyncForm } from '../../src/renderer/components/SyncForm';
import { incrementalWindow, syncCutoff } from '../../src/renderer/lib/sync-window';

vi.mock('../../src/renderer/lib/job-store', () => ({ jobStore: { trackJob: vi.fn() } }));

const bounds = { start: '2026-06-11', end: '2026-12-10' };
const props = { ready: true, syncBlocked: false, tushareConfigured: false };
const startDataSync = vi.fn(async () => ({ data: { job: {} } }));
const submit = () => screen.getByRole('button', { name: '开始同步' });

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2026-12-14T08:00:00Z'));
  Object.defineProperty(window, 'tideseeker', { configurable: true, value: { api: { startDataSync } } });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
  delete (window as Partial<Window>).tideseeker;
});

it.each([
  ['2026-12-14T07:59:59Z', '2026-12-11'], // Monday, before the Shanghai cutoff
  ['2026-12-14T08:00:00Z', '2026-12-14'],
  ['2026-12-11T16:01:00Z', '2026-12-11'], // Saturday in Shanghai
  ['2026-12-13T08:00:00Z', '2026-12-11'],
  ['2027-01-01T08:00:00Z', '2027-01-01'], // request ceiling only; no guessed exchange holiday
])('uses Shanghai, not client time, at %s', (time, ceiling) => {
  expect(syncCutoff(new Date(time))).toBe(ceiling);
});

it('waits for bounds and submits only the missing tail, including leap days', async () => {
  expect(incrementalWindow({ start: '2024-01-02', end: '2024-02-28' }, '2024-03-01'))
    .toEqual({ start: '2024-02-29', end: '2024-03-01' });
  const { rerender } = render(<SyncForm {...props} dateBounds={undefined} />);
  expect(submit()).toHaveProperty('disabled', true);
  expect(screen.queryByText('本次同步：')).toBeNull();
  rerender(<SyncForm {...props} dateBounds={bounds} />);
  expect(screen.queryByLabelText('开始日期')).toBeNull();
  expect(screen.queryByLabelText('结束日期')).toBeNull();
  expect(screen.getByText('本次同步：').parentElement?.textContent)
    .toBe('本次同步：2026/12/11 至 2026/12/14');
  await act(async () => { fireEvent.click(submit()); });
  expect(startDataSync).toHaveBeenCalledWith({ provider: 'baostock', start: '2026-12-11', end: '2026-12-14' });
});

it('never repeats the old window silently, and preserves a manual draft across a status refresh', async () => {
  const current = { ...bounds, end: '2026-12-14' };
  const { rerender } = render(<SyncForm {...props} dateBounds={current} />);
  expect(submit()).toHaveProperty('disabled', true);
  expect(screen.queryByText('本次同步：')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /刷新历史/ }));
  for (const name of ['开始日期', '结束日期']) {
    expect(screen.getByLabelText(name)).toHaveProperty('type', 'date');
    expect(screen.getByLabelText(name)).toHaveProperty('readOnly', false);
  }
  fireEvent.change(screen.getByLabelText('结束日期'), { target: { value: '2026-12-10' } });
  rerender(<SyncForm {...props} dateBounds={{ ...current, end: '2026-12-15' }} />);
  fireEvent.click(screen.getByRole('button', { name: '更新到最近' }));
  expect(submit()).toHaveProperty('disabled', true);
  fireEvent.click(screen.getByRole('button', { name: /刷新历史/ }));
  await act(async () => { fireEvent.click(submit()); });
  expect(startDataSync).toHaveBeenCalledWith({ provider: 'baostock', ...bounds });
});

it('offers a first sync for an empty workspace and blocks future and inverted ranges', () => {
  render(<SyncForm {...props} dateBounds={null} />);
  expect(screen.getByText(/首次同步区间/)).toBeTruthy();
  expect(submit()).toHaveProperty('disabled', false);
  for (const value of ['2026-12-15', '2026-12-10', '']) {
    fireEvent.change(screen.getByLabelText('结束日期'), { target: { value } });
    expect(submit()).toHaveProperty('disabled', true);
    fireEvent.submit(submit().closest('form')!);
  }
  expect(startDataSync).not.toHaveBeenCalled();
});

it('refreshes the cutoff after sleep and rejects a stale future range at submit', () => {
  vi.setSystemTime(new Date('2026-12-14T07:59:59Z'));
  render(<SyncForm {...props} dateBounds={{ ...bounds, end: '2026-12-11' }} />);
  expect(submit()).toHaveProperty('disabled', true);
  act(() => { vi.advanceTimersByTime(60_000); });
  expect(submit()).toHaveProperty('disabled', false);
  vi.setSystemTime(new Date('2026-12-14T07:59:59Z'));
  fireEvent.click(submit());
  expect(startDataSync).not.toHaveBeenCalled();
  expect(submit()).toHaveProperty('disabled', true);
});
