import { mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';

const dialogMock = vi.hoisted(() => ({
  showSaveDialog: vi.fn(),
  showOpenDialog: vi.fn(),
}));

vi.mock('electron', () => ({
  dialog: dialogMock,
}));

import { PortableWorkspaceError } from '../../electron/portable';
import { workspacePicker } from '../../electron/workspace-picker';

const tempDirs: string[] = [];

afterEach(() => {
  vi.clearAllMocks();
  while (tempDirs.length > 0) {
    const dir = tempDirs.pop();
    if (dir) rmSync(dir, { recursive: true, force: true });
  }
});

function fakeWindow(destroyed = false) {
  return { isDestroyed: () => destroyed } as never;
}

describe('workspacePicker', () => {
  it('throws NO_WINDOW when the owner window is missing or destroyed', async () => {
    await expect(workspacePicker(() => null)('export')).rejects.toThrow('NO_WINDOW');
    await expect(workspacePicker(() => fakeWindow(true))('preview')).rejects.toThrow('NO_WINDOW');
  });

  it('handles export cancel, missing extension suffix, and existing suffix', async () => {
    const picker = workspacePicker(() => fakeWindow());
    dialogMock.showSaveDialog.mockResolvedValueOnce({ canceled: true, filePath: undefined });
    await expect(picker('export')).resolves.toBeNull();

    dialogMock.showSaveDialog.mockResolvedValueOnce({ canceled: false, filePath: 'C:\\backups\\daily' });
    await expect(picker('export')).resolves.toBe('C:\\backups\\daily.tidebackup');

    dialogMock.showSaveDialog.mockResolvedValueOnce({ canceled: false, filePath: 'C:\\backups\\daily.tidebackup' });
    await expect(picker('export')).resolves.toBe('C:\\backups\\daily.tidebackup');
  });

  it('handles preview cancel and selected backup file', async () => {
    const picker = workspacePicker(() => fakeWindow());
    dialogMock.showOpenDialog.mockResolvedValueOnce({ canceled: true, filePaths: [] });
    await expect(picker('preview')).resolves.toBeNull();

    dialogMock.showOpenDialog.mockResolvedValueOnce({ canceled: false, filePaths: ['C:\\backups\\a.tidebackup'] });
    await expect(picker('preview')).resolves.toBe('C:\\backups\\a.tidebackup');
  });

  it('guards portable restore targets inside the application directory', async () => {
    const root = mkdtempSync(join(tmpdir(), 'ts-picker-'));
    tempDirs.push(root);
    const appDir = join(root, 'app');
    const resources = join(appDir, 'resources');
    const external = join(root, 'external-parent');
    mkdirSync(resources, { recursive: true });
    mkdirSync(external, { recursive: true });

    const picker = workspacePicker(() => fakeWindow(), resources);
    dialogMock.showOpenDialog.mockResolvedValueOnce({ canceled: true, filePaths: [] });
    await expect(picker('restore')).resolves.toBeNull();

    dialogMock.showOpenDialog.mockResolvedValueOnce({ canceled: false, filePaths: [resources] });
    await expect(picker('restore')).rejects.toBeInstanceOf(PortableWorkspaceError);

    dialogMock.showOpenDialog.mockResolvedValueOnce({ canceled: false, filePaths: [external] });
    await expect(picker('restore')).resolves.toBe(external);
  });
});
