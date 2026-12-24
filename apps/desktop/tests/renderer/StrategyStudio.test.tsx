import './dialog-test-dom';
import type { ApiMethods } from '../../src/shared/ipc-contract';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { components } from '../../src/shared/api-types';
import { StrategyStudioPage } from '../../src/renderer/pages/StrategyStudio';

const engineState = vi.hoisted(() => ({ status: 'READY' as 'READY' | 'STARTING' }));

vi.mock('../../src/renderer/lib/job-store', () => ({
  useJobStore: () => ({ engine: { status: engineState.status, message: null }, jobs: [] }),
}));

type StrategyConfig = components['schemas']['StrategyConfig'];
type StrategyDetail = components['schemas']['StrategyDetailResponse'];

const config: StrategyConfig = {
  id: 'a_share_mf_focus_v3',
  version: '1',
  routes: {
    BULL_LARGE: 'bull_large',
    BULL_SMALL: 'bull_small',
    OSC_LARGE: 'osc_large',
    OSC_SMALL: 'osc_small',
    BEAR_RISK_OFF: 'bear_risk_off',
  },
  sub_strategies: {
    bull_large: { top_k: 5, factors: [{ id: 'manual_signal', weight: 0.6, direction: null }] },
    bull_small: { top_k: 0, factors: [] },
    osc_large: { top_k: 4, factors: [{ id: 'momentum_20d', weight: 1, direction: 'desc' }] },
    osc_small: { top_k: 3, factors: [{ id: 'momentum_20d', weight: 1, direction: 'desc' }] },
    bear_risk_off: { top_k: 0, factors: [] },
  },
  universe_filters: [
    { field: 'is_st', op: 'eq', value: false },
    { field: 'is_suspended', op: 'eq', value: false },
    { field: 'board', op: 'in', value: ['MAIN', 'STAR'] },
    { field: 'industry_l1', op: 'eq', value: '先进制造' },
  ],
};

const metadata: components['schemas']['StrategyMetadata'] = {
  id: 'a_share_mf_focus_v3', version: '1', is_builtin: true, is_active: true, content_hash: 'a'.repeat(64), updated_at: null,
};

const detail: StrategyDetail = {
  metadata,
  yaml_content: 'id: a_share_mf_focus_v3\nversion: "1"\n',
  parsed_config: config,
  available_factors: [
    { id: 'manual_signal', lookback_days: 20, default_direction: null, requires_fundamental: false, display_name: '人工信号', category: '情绪' },
    { id: 'momentum_20d', lookback_days: 20, default_direction: 'desc', requires_fundamental: false, display_name: '20 日动量', category: '趋势' },
    { id: 'roe_ttm', lookback_days: 240, default_direction: 'desc', requires_fundamental: true, display_name: '净资产收益率', category: '质量' },
  ],
  universe_filter_schema: {
    boolean_fields: ['is_st', 'is_suspended'],
    text_fields: ['ts_code', 'board', 'exchange', 'industry_l1'],
    numeric_fields: ['close', 'volume', 'amount', 'turnover_rate', 'total_mv', 'circ_mv'],
    operators: ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'in', 'not_in'],
    units: { close: 'CNY/share', volume: 'share', amount: 'CNY', turnover_rate: '%', total_mv: 'CNY', circ_mv: 'CNY' },
    boards: ['MAIN', 'CHINEXT', 'STAR', 'BSE'],
  },
};

const validationFailure: components['schemas']['StrategyValidationResponse'] = {
  valid: false,
  content_hash: null,
  parsed_config: null,
  normalized_yaml: null,
  errors: [{ loc: ['routes', 'BEAR_RISK_OFF'], code: 'MISSING_ROUTE', message: '缺少五态路由。' }],
};

function makeApi() {
  const strategies = [
    metadata,
    { ...metadata, id: 'custom_alpha', is_builtin: false, is_active: true },
    { ...metadata, id: 'custom_inactive', is_builtin: false, is_active: false },
  ];
  const api = {
    listStrategies: vi.fn(async () => ({ data: { items: strategies, total: strategies.length } })),
    getStrategyDetail: vi.fn(async (id: string) => ({
      data: {
        ...detail,
        metadata: {
          ...metadata,
          id,
          is_builtin: id === 'a_share_mf_focus_v3',
          is_active: id !== 'custom_inactive',
        },
        parsed_config: { ...config, id },
      },
    })),
    validateStrategy: vi.fn(async (request: components['schemas']['StrategyValidateRequest']) => {
      if (request.yaml_content === 'invalid_yaml: [') return { data: validationFailure };
      const parsedConfig = request.parsed_config ?? config;
      return {
        data: {
          valid: true,
          content_hash: 'validated-hash',
          parsed_config: parsedConfig,
          normalized_yaml: 'normalized strategy yaml\n',
          errors: [],
        },
      };
    }),
    createStrategy: vi.fn<ApiMethods['createStrategy']>(async (request: components['schemas']['StrategyCreateRequest']) => ({
      data: {
        metadata: { ...metadata, id: request.id, is_builtin: false, is_active: request.is_active },
        yaml_content: request.yaml_content,
        parsed_config: { ...config, id: request.id },
      },
    })),
    updateStrategy: vi.fn<ApiMethods['updateStrategy']>(async () => ({ data: { metadata } })),
  };
  return api;
}

function renderPage(api = makeApi(), engineStatus: 'READY' | 'STARTING' = 'READY') {
  engineState.status = engineStatus;
  Object.defineProperty(window, 'tideseeker', {
    configurable: true,
    value: { api, engine: { getLifecycleState: vi.fn(), restart: vi.fn(), onLifecycleChange: vi.fn(() => () => undefined) } },
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } } });
  return {
    ...render(<QueryClientProvider client={client}><StrategyStudioPage onGoToBacktest={vi.fn()} /></QueryClientProvider>),
    api,
    client,
  };
}

beforeEach(() => { vi.clearAllMocks(); engineState.status = 'READY'; });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('StrategyStudio', () => {

  it('keeps archive separate from activation and protects unsaved drafts and built-ins', async () => {
    const base = makeApi();
    const strategies = (await base.listStrategies()).data.items;
    const disabled = strategies.find((item) => item.id === 'custom_inactive')!;
    let archived = false;
    const api = {
      ...base,
      listStrategies: vi.fn(async (filter?: { archived?: boolean }) => {
        const items = filter?.archived
          ? (archived ? [{ ...disabled, record_revision: 1, archived_at: '2026-01-01' }] : [])
          : strategies.filter((item) => !archived || item.id !== disabled.id);
        return { data: { items, total: items.length } };
      }),
      setStrategyArchive: vi.fn(async (_id: string, body: { archived: boolean }) => {
        archived = body.archived;
        return { data: { archived_at: archived ? '2026-01-01' : null, record_revision: archived ? 1 : 2 } };
      }),
    };
    renderPage(api);
    await screen.findByRole('heading', { name: metadata.id });
    expect(screen.queryByRole('button', { name: '归档策略' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: /custom_inactive/ }));
    await screen.findByRole('heading', { name: 'custom_inactive' });
    fireEvent.click(screen.getByRole('button', { name: '更多操作' }));
    fireEvent.click(screen.getByRole('button', { name: '归档策略' }));
    expect(api.setStrategyArchive).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: '确认归档' }));
    await screen.findByText(/已归档 custom_inactive/);
    expect(api.setStrategyArchive).toHaveBeenCalledWith('custom_inactive', {
      archived: true, expected_revision: 0, expected_content_hash: metadata.content_hash,
    });
    fireEvent.click(screen.getByRole('button', { name: '查看已归档' }));
    fireEvent.click(await screen.findByRole('button', { name: '恢复策略 custom_inactive' }));
    await screen.findByText(/已恢复 custom_inactive/);
    expect(api.setStrategyArchive).toHaveBeenLastCalledWith('custom_inactive', {
      archived: false, expected_revision: 1, expected_content_hash: metadata.content_hash,
    });
    await screen.findByRole('heading', { name: 'custom_inactive' });
    fireEvent.click(screen.getByRole('button', { name: '更多操作' }));
    expect(screen.getByRole('button', { name: '启用策略' })).toBeTruthy();
    expect(api.updateStrategy).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText('top_k bull_large'), { target: { value: '7' } });
    expect(screen.getByRole('button', { name: '归档策略' })).toHaveProperty('disabled', true);
  });

  it('keeps drafts on cancel and discards only on explicit confirmation', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /custom_alpha/ }));
    await screen.findByRole('heading', { name: 'custom_alpha' });
    fireEvent.change(screen.getByLabelText('top_k bull_large'), { target: { value: '7' } });
    const other = screen.getByRole('button', { name: /custom_inactive/ });
    fireEvent.click(other);
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('取消'));
    expect(screen.getByLabelText('top_k bull_large')).toHaveProperty('value', '7');
    fireEvent.click(other);
    fireEvent.click(screen.getByRole('button', { name: '放弃并继续' }));
    await screen.findByRole('heading', { name: 'custom_inactive' });
  });

  it('deletes only archived custom versions, explains blocked references, and sends the original hash', async () => {
    const base = makeApi();
    const builtin = { ...metadata, archived_at: '2026-01-01', record_revision: 1 };
    const custom = { ...builtin, id: 'custom_archived', is_builtin: false, record_revision: 9 };
    let deleted = false;
    const api = {
      ...base,
      listStrategies: vi.fn(async (filter?: { archived?: boolean }) => {
        if (!filter?.archived) return base.listStrategies();
        const items = deleted ? [builtin] : [builtin, custom];
        return { data: { items, total: items.length } };
      }),
      deleteStrategy: vi.fn<ApiMethods['deleteStrategy']>(async (id) => {
        deleted = true;
        return { data: { deleted: true, id } };
      }).mockResolvedValueOnce({ error: { code: 'CONFLICT', message: 'blocked', details: { reason: 'STRATEGY_IN_USE' } } }),
    };
    renderPage(api);
    await screen.findByRole('heading', { name: metadata.id });
    expect(screen.queryByRole('button', { name: /永久删除/ })).toBeNull();
    fireEvent.click(screen.getByText('查看已归档'));
    const remove = await screen.findByRole('button', { name: '永久删除策略 custom_archived' });
    expect(screen.queryByRole('button', { name: '永久删除策略 ' + metadata.id })).toBeNull();
    fireEvent.click(remove);
    const modal = within(screen.getByRole('alertdialog'));
    fireEvent.click(modal.getByText('取消'));
    expect(api.deleteStrategy).not.toHaveBeenCalled();
    fireEvent.click(remove);
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('永久删除'));
    await screen.findByText(/仍被历史记录引用/);
    expect(api.deleteStrategy).toHaveBeenCalledWith(custom.id, { expected_revision: 9, expected_content_hash: metadata.content_hash });
    await waitFor(() => expect(remove).toHaveProperty('disabled', false));
    fireEvent.click(remove);
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('永久删除'));
    await screen.findByText(/已永久删除策略 custom_archived/);
    await waitFor(() => expect(screen.queryByRole('button', { name: '永久删除策略 custom_archived' })).toBeNull());
  });

  it('shows friendly engine gating and does not query while the engine is unavailable', async () => {
    const api = makeApi();
    renderPage(api, 'STARTING');

    expect(await screen.findByText('策略配置暂不可用')).toBeTruthy();
    expect(api.listStrategies).not.toHaveBeenCalled();
    expect(api.getStrategyDetail).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: '新建策略' })).toHaveProperty('disabled', true);
  });

  it('protects built-in configuration and creates a custom copy through engine validation', async () => {
    const api = makeApi();
    renderPage(api);
    expect(await screen.findByRole('heading', { name: 'a_share_mf_focus_v3' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '保存变更' })).toBeNull();
    expect(screen.queryByRole('button', { name: '停用策略' })).toBeNull();
    expect(screen.queryByRole('button', { name: '更多操作' })).toBeNull();
    expect(screen.queryByLabelText('五态路由 BEAR_RISK_OFF')).toBeNull();
    expect(screen.queryByLabelText('top_k bull_large')).toBeNull();
    expect(screen.queryByRole('button', { name: '添加因子' })).toBeNull();
    expect(screen.getByRole('button', { name: /风险防御.*bear_risk_off/ })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '复制为自定义策略' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('新策略 ID'), { target: { value: 'copy_alpha' } });
    fireEvent.click(within(dialog).getByRole('button', { name: '校验并创建' }));

    await waitFor(() => expect(api.validateStrategy).toHaveBeenCalledWith({
      parsed_config: expect.objectContaining({ id: 'copy_alpha' }),
    }));
    await waitFor(() => expect(api.createStrategy).toHaveBeenCalledWith({
      id: 'copy_alpha',
      yaml_content: 'normalized strategy yaml\n',
      is_active: true,
    }));
    expect(api.updateStrategy).not.toHaveBeenCalled();
    expect(await screen.findByRole('heading', { name: 'copy_alpha' })).toBeTruthy();
  });

  it('maps all five regimes, focuses one sub-strategy at a time, requires direction when null, and shows weight sum', async () => {
    renderPage();
    expect(await screen.findByRole('heading', { name: 'a_share_mf_focus_v3' })).toBeTruthy();
    expect(screen.getByRole('button', { name: /风险防御.*bear_risk_off/ })).toBeTruthy();
    expect(screen.getByText('未指定')).toBeTruthy();
    expect(screen.getByText(/权重和 0\.6000/)).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'osc_large' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /大盘震荡/ }));
    expect(await screen.findByRole('heading', { name: 'osc_large' })).toBeTruthy();
    expect(screen.getByText(/目标入选/).textContent).toBe('目标入选 4 只');

    fireEvent.click(screen.getByRole('button', { name: /custom_alpha/ }));
    await screen.findByRole('heading', { name: 'custom_alpha' });
    const direction = screen.getByLabelText('方向 bull_large 1');
    expect(direction).toHaveProperty('required', true);
    expect(direction).toHaveProperty('value', '');
    expect(screen.queryByLabelText('top_k osc_large')).toBeNull();
  });

  it('locks a zero top_k branch to cash-only and clears its factors', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /custom_alpha/ }));
    await screen.findByRole('heading', { name: 'custom_alpha' });
    fireEvent.change(screen.getByLabelText('top_k bull_large'), { target: { value: '0' } });

    expect(await screen.findByText(/因子列表已清空且不参与权重和校验/)).toBeTruthy();
    expect(screen.queryByLabelText('因子 bull_large 1')).toBeNull();
    expect(screen.getAllByText('空仓模式').length).toBeGreaterThanOrEqual(3);
  });

  it('normalizes factor weights to 1.0000 with one click on custom strategies', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /custom_alpha/ }));
    await screen.findByRole('heading', { name: 'custom_alpha' });
    await screen.findByText(/权重和 0\.6000/);

    fireEvent.click(screen.getByRole('button', { name: '一键归一化' }));
    expect(await screen.findByText(/权重和 1\.0000 · 已满足 1\.0000/)).toBeTruthy();
  });

  it('shows strong safety warnings when excluding filters are removed and explains industry reference timing', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /custom_alpha/ }));
    await screen.findByRole('heading', { name: 'custom_alpha' });

    fireEvent.click(screen.getByRole('tab', { name: /股票池过滤/ }));
    await screen.findByText('行业分类基于当前最新参考表，长周期历史回测可能存在轻微行业归属偏移。');
    fireEvent.click(screen.getByRole('button', { name: '删除过滤条件 1' }));

    const warning = await screen.findByRole('alert');
    expect(warning.textContent).toContain('缺少 is_st = false');
    expect(warning.textContent).toContain('可能纳入 ST 股票');
  });

  it('uses engine validation for both editor directions, keeps invalid YAML visible, and does not mark built-in as dirty', async () => {
    const api = makeApi();
    renderPage(api);
    await screen.findByRole('heading', { name: 'a_share_mf_focus_v3' });

    fireEvent.click(screen.getByRole('tab', { name: 'YAML 源码' }));
    const editor = await screen.findByRole('textbox', { name: '策略 YAML 源码' });
    await waitFor(() => expect(api.validateStrategy).toHaveBeenCalledWith({
      parsed_config: expect.objectContaining({ id: 'a_share_mf_focus_v3' }),
    }));
    expect(editor).toHaveProperty('value', 'normalized strategy yaml\n');
    expect(screen.queryByText(/有未保存草稿/)).toBeNull();

    fireEvent.change(editor, { target: { value: 'invalid_yaml: [' } });
    fireEvent.click(screen.getByRole('button', { name: '校验配置' }));
    expect(await screen.findByText('MISSING_ROUTE')).toBeTruthy();
    expect(screen.getByText('缺少五态路由。')).toBeTruthy();
    expect(screen.getByRole('textbox', { name: '策略 YAML 源码' })).toHaveProperty('value', 'invalid_yaml: [');

    fireEvent.change(screen.getByRole('textbox', { name: '策略 YAML 源码' }), { target: { value: 'valid_yaml: true' } });
    fireEvent.click(screen.getByRole('tab', { name: '五态与因子' }));
    expect(await screen.findByRole('button', { name: /风险防御.*bear_risk_off/ })).toBeTruthy();
    expect(api.validateStrategy).toHaveBeenCalledWith({ yaml_content: 'invalid_yaml: [' });
    expect(api.validateStrategy).toHaveBeenCalledWith({ yaml_content: 'valid_yaml: true' });
  });

  it('preserves unsaved draft edits when the same strategy detail is refetched with an unchanged hash', async () => {
    const api = makeApi();
    const { client } = renderPage(api);
    fireEvent.click(await screen.findByRole('button', { name: /custom_alpha/ }));
    await screen.findByRole('heading', { name: 'custom_alpha' });
    fireEvent.change(screen.getByLabelText('top_k bull_large'), { target: { value: '8' } });
    expect(screen.getByLabelText('top_k bull_large')).toHaveProperty('value', '8');

    await client.refetchQueries({ queryKey: ['strategy-detail', 'custom_alpha'] });
    await waitFor(() => {
      const customCalls = api.getStrategyDetail.mock.calls.filter(([id]) => id === 'custom_alpha');
      expect(customCalls.length).toBeGreaterThanOrEqual(2);
    });
    expect(screen.getByLabelText('top_k bull_large')).toHaveProperty('value', '8');
  });

  it('disables backtest for inactive strategies and displays precise reason details from the API', async () => {
    const api = makeApi();
    renderPage(api);
    fireEvent.click(await screen.findByRole('button', { name: /custom_inactive/ }));
    await screen.findByRole('heading', { name: 'custom_inactive' });
    expect(screen.getByRole('button', { name: '去回测实验室验证' })).toHaveProperty('disabled', true);
    expect(screen.getByText('该策略已停用，不能发起新的回测；启用后可继续验证。')).toBeTruthy();

    api.updateStrategy.mockResolvedValue({
      error: { code: 'CONFLICT', message: 'conflict', details: { reason: 'STRATEGY_INACTIVE' } },
    });
    fireEvent.click(screen.getByRole('button', { name: '更多操作' }));
    fireEvent.click(screen.getByRole('button', { name: '启用策略' }));
    await waitFor(() => expect(api.updateStrategy).toHaveBeenCalledWith('custom_inactive', { is_active: true }));
    expect(await screen.findByText('该策略已停用，请先启用后再发起回测。')).toBeTruthy();
  });

  it('shows localized duplicate and immutable error reasons returned by the API', async () => {
    const duplicateApi = makeApi();
    duplicateApi.createStrategy.mockResolvedValue({
      error: { code: 'CONFLICT', message: 'already exists', details: { reason: 'STRATEGY_ALREADY_EXISTS' } },
    });
    renderPage(duplicateApi);
    await screen.findByRole('heading', { name: 'a_share_mf_focus_v3' });
    fireEvent.click(screen.getByRole('button', { name: '复制为自定义策略' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('新策略 ID'), { target: { value: 'new_copy' } });
    fireEvent.click(within(dialog).getByRole('button', { name: '校验并创建' }));
    expect(await within(dialog).findByText('策略 ID 已存在，请换一个 ID。')).toBeTruthy();
    cleanup();

    const immutableApi = makeApi();
    immutableApi.updateStrategy.mockResolvedValue({
      error: { code: 'FORBIDDEN', message: 'forbidden', details: { reason: 'BUILTIN_STRATEGY_IMMUTABLE' } },
    });
    renderPage(immutableApi);
    fireEvent.click(await screen.findByRole('button', { name: /custom_alpha/ }));
    await screen.findByRole('heading', { name: 'custom_alpha' });
    fireEvent.change(screen.getByLabelText('top_k bull_large'), { target: { value: '6' } });
    fireEvent.click(screen.getByRole('button', { name: '保存变更' }));
    await waitFor(() => expect(immutableApi.updateStrategy).toHaveBeenCalledWith('custom_alpha', { yaml_content: 'normalized strategy yaml\n' }));
    expect(await screen.findByText('内置策略受保护，请先复制为自定义策略后再编辑。')).toBeTruthy();
  });

  it('keeps active tab, focused regime, save notice, and trailing commas in list filters', async () => {
    const base = makeApi();
    let saved = false;
    const api = {
      ...base,
      getStrategyDetail: vi.fn(async (id: string) => {
        const current = await base.getStrategyDetail(id);
        if (saved && id === 'custom_alpha') {
          return {
            data: {
              ...current.data,
              metadata: {
                ...current.data.metadata,
                content_hash: 'b'.repeat(64),
              },
            },
          };
        }
        return current;
      }),
      updateStrategy: vi.fn<ApiMethods['updateStrategy']>(async () => {
        saved = true;
        return {
          data: {
            metadata: {
              ...metadata,
              id: 'custom_alpha',
              is_builtin: false,
              content_hash: 'b'.repeat(64),
            },
          },
        };
      }),
    };
    renderPage(api);
    fireEvent.click(await screen.findByRole('button', { name: /custom_alpha/ }));
    await screen.findByRole('heading', { name: 'custom_alpha' });

    fireEvent.click(screen.getByRole('tab', { name: /^股票池过滤/ }));
    fireEvent.click(screen.getByRole('button', { name: '添加过滤条件' }));
    const fieldSelect = screen.getAllByLabelText(/^筛选字段/).at(-1)!;
    fireEvent.change(fieldSelect, { target: { value: 'industry_l1' } });
    fireEvent.change(screen.getAllByLabelText(/^筛选操作/).at(-1)!, { target: { value: 'in' } });
    const valueInput = screen.getAllByLabelText(/^筛选值/).at(-1)!;
    fireEvent.change(valueInput, { target: { value: '银行,' } });
    expect(valueInput).toHaveProperty('value', '银行,');
    fireEvent.change(valueInput, { target: { value: '银行, 医药' } });
    expect(valueInput).toHaveProperty('value', '银行, 医药');

    fireEvent.click(screen.getByRole('button', { name: '保存变更' }));
    expect(await screen.findByText('策略变更已保存。')).toBeTruthy();
    expect(screen.getByRole('tab', { name: /^股票池过滤/ }).getAttribute('aria-selected')).toBe('true');
  });

  it('renders sentiment routes strip and rule-based risk fields for short-term strategies', async () => {
    const api = makeApi();
    const stConfig: StrategyConfig = {
      id: 'custom_sent_sample',
      version: '1',
      routes: {
        BULL_LARGE: 'bull_momentum',
        BULL_SMALL: 'bull_momentum',
        OSC_LARGE: 'osc_pullback',
        OSC_SMALL: 'osc_pullback',
        BEAR_RISK_OFF: 'cash_defense',
      },
      sentiment_routes: {
        ST_BULL_ACTIVE: 'bull_momentum',
        ST_OSC_ACTIVE: 'osc_pullback',
        ST_BEAR_REBOUND: 'osc_pullback',
        ST_CASH_DEFENSE: 'cash_defense',
      },
      sub_strategies: {
        bull_momentum: {
          top_k: 3,
          max_position_weight: 0.3334,
          exit_mode: 'rules',
          max_holding_days: 5,
          stop_loss_pct: 0.08,
          trailing_stop_activate_pct: 0.1,
          trailing_stop_drawdown_pct: 0.06,
          factors: [{ id: 'momentum_20d', weight: 1, direction: 'desc' }],
        },
        osc_pullback: {
          top_k: 2,
          max_position_weight: 0.3334,
          exit_mode: 'rules',
          max_holding_days: 5,
          stop_loss_pct: 0.05,
          factors: [{ id: 'momentum_20d', weight: 1, direction: 'desc' }],
        },
        cash_defense: { top_k: 0, factors: [] },
      },
      universe_filters: [{ field: 'is_st', op: 'eq', value: false }],
    };
    api.listStrategies.mockResolvedValue({
      data: {
        items: [{ ...metadata, id: 'custom_sent_sample', is_builtin: true, is_active: true }],
        total: 1,
      },
    });
    api.getStrategyDetail.mockResolvedValue({
      data: {
        ...detail,
        metadata: { ...metadata, id: 'custom_sent_sample', is_builtin: true, is_active: true },
        parsed_config: stConfig,
      },
    });
    renderPage(api);
    await screen.findByRole('heading', { name: 'custom_sent_sample' });
    // Read-only view summarizes branch constraints cleanly without disabled inputs.
    expect(screen.getByText(/分支约束：/)).toBeTruthy();
    expect(screen.getByText(/单票 ≤ 33%/)).toBeTruthy();
    expect(screen.getByText(/最长持仓 5 日/)).toBeTruthy();
    expect(screen.getByText(/硬止损 8%/)).toBeTruthy();
    expect(screen.getByText(/共用于：大盘趋势、小盘趋势/)).toBeTruthy();
    expect(screen.queryByLabelText('单票上限 bull_momentum')).toBeNull();

    fireEvent.click(screen.getByRole('tab', { name: '调度与风控' }));
    const strip = await screen.findByRole('region', { name: '短线情绪路由映射' });
    expect(within(strip).getByText('牛市积极')).toBeTruthy();
    expect(within(strip).getAllByText('空仓防御').length).toBeGreaterThanOrEqual(1);
  });

  it('clears max_industry_positions when switching a branch to cash-only and exposes macro and overlay controls', async () => {
    const api = makeApi();
    const flagshipConfig: StrategyConfig = {
      id: 'custom_flagship',
      version: '1',
      routes: {
        BULL_LARGE: 'bull_all_a',
        BULL_SMALL: 'bull_all_a',
        OSC_LARGE: 'defensive_main',
        OSC_SMALL: 'defensive_main',
        BEAR_RISK_OFF: 'defensive_main',
      },
      macro_routes: {
        MACRO_BULL: 'bull_all_a',
        MACRO_DEFENSIVE: 'defensive_main',
      },
      exposure_overlay: {
        mode: 'vol_slot',
        target_vol: 0.22,
        min_exposure: 0.2,
        defensive_cap: 0.7,
        deadband: 0.15,
        min_slots: 1,
        reentry_cooldown_days: 10,
      },
      sub_strategies: {
        bull_all_a: {
          top_k: 3,
          max_industry_positions: 2,
          max_position_weight: 0.35,
          factors: [{ id: 'momentum_20d', weight: 1, direction: 'desc' }],
        },
        defensive_main: {
          top_k: 2,
          max_industry_positions: 1,
          max_position_weight: 0.28,
          factors: [{ id: 'roe_ttm', weight: 1, direction: 'desc' }],
        },
      },
      universe_filters: [{ field: 'is_st', op: 'eq', value: false }],
    };
    api.listStrategies.mockResolvedValue({
      data: {
        items: [{ ...metadata, id: 'custom_flagship', is_builtin: false, is_active: true }],
        total: 1,
      },
    });
    api.getStrategyDetail.mockResolvedValue({
      data: {
        ...detail,
        metadata: { ...metadata, id: 'custom_flagship', is_builtin: false, is_active: true },
        parsed_config: flagshipConfig,
      },
    });
    renderPage(api);

    await screen.findByRole('heading', { name: 'custom_flagship' });
    // Expand branch constraints inline on custom strategy.
    expect(screen.queryByLabelText('同行业上限 bull_all_a')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '调整约束' }));
    expect(screen.getByLabelText('同行业上限 bull_all_a')).toHaveProperty('value', '2');

    // Switch to 调度与风控 tab to edit macro routes and exposure overlay.
    fireEvent.click(screen.getByRole('tab', { name: '调度与风控' }));
    const macroSection = await screen.findByRole('region', { name: '宏观周期路由映射' });
    expect(within(macroSection).getByLabelText('宏观路由 MACRO_BULL')).toHaveProperty('value', 'bull_all_a');
    expect(screen.getByLabelText('目标波动率')).toHaveProperty('value', '0.22');

    // Update overlay target_vol and macro route, and verify clone isolation.
    fireEvent.change(screen.getByLabelText('目标波动率'), { target: { value: '0.25' } });
    fireEvent.change(within(macroSection).getByLabelText('宏观路由 MACRO_DEFENSIVE'), {
      target: { value: 'bull_all_a' },
    });
    expect(flagshipConfig.exposure_overlay?.target_vol).toBe(0.22);
    expect(flagshipConfig.macro_routes?.MACRO_DEFENSIVE).toBe('defensive_main');

    // Switch back to 五态与因子 and set top_k to 0 to clear max_industry_positions.
    fireEvent.click(screen.getByRole('tab', { name: '五态与因子' }));
    fireEvent.change(screen.getByLabelText('top_k bull_all_a'), { target: { value: '0' } });
    fireEvent.click(screen.getByRole('button', { name: '校验配置' }));
    await waitFor(() => expect(api.validateStrategy).toHaveBeenCalled());
    const callArg = api.validateStrategy.mock.calls.at(-1)?.[0];
    expect(callArg?.parsed_config?.sub_strategies?.bull_all_a?.max_industry_positions).toBeNull();
    expect(callArg?.parsed_config?.sub_strategies?.bull_all_a?.top_k).toBe(0);
    expect(callArg?.parsed_config?.exposure_overlay?.target_vol).toBe(0.25);
    expect(callArg?.parsed_config?.macro_routes?.MACRO_DEFENSIVE).toBe('bull_all_a');
  });

  it('cloneConfig deep-clones exposure_overlay', async () => {
    const { cloneConfig } = await import('../../src/renderer/pages/StrategyStudio/helpers');
    const original: StrategyConfig = {
      ...config,
      exposure_overlay: {
        mode: 'vol_prop',
        target_vol: 0.22,
        min_exposure: 0.2,
        defensive_cap: 0.7,
        deadband: 0.15,
        min_slots: 1,
        reentry_cooldown_days: 10,
      },
    };
    const cloned = cloneConfig(original);
    expect(cloned.exposure_overlay).toEqual(original.exposure_overlay);
    expect(cloned.exposure_overlay).not.toBe(original.exposure_overlay);
    cloned.exposure_overlay!.target_vol = 0.4;
    expect(original.exposure_overlay?.target_vol).toBe(0.22);
  });
});
