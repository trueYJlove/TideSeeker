import { dialog, type BrowserWindow } from 'electron';
import { extname } from 'node:path';
import { guardRestoreParent } from './portable';

export type WorkspacePicker = (action: 'export' | 'preview' | 'restore') => Promise<string | null>;

// The isolated renderer receives neither raw paths nor general-purpose filesystem IPC.
export function workspacePicker(
  getWindow: () => BrowserWindow | null,
  portableResources?: string,
): WorkspacePicker {
  return async (action) => {
    const owner = getWindow();
    if (!owner || owner.isDestroyed()) throw new Error('NO_WINDOW');
    const filters = [{ name: 'TideSeeker 工作区备份', extensions: ['tidebackup'] }];
    if (action === 'export') {
      const { canceled, filePath } = await dialog.showSaveDialog(owner, {
        title: '导出到新文件（不覆盖已有备份）',
        defaultPath: 'TideSeeker-' + new Date().toISOString().slice(0, 10) + '.tidebackup',
        filters,
      });
      if (canceled || !filePath) return null;
      return extname(filePath) ? filePath : filePath + '.tidebackup';
    }
    const { canceled, filePaths } = await dialog.showOpenDialog(owner, action === 'preview'
      ? { title: '选择可信的 TideSeeker 备份', filters, properties: ['openFile'] }
      : { title: '选择存放新工作区的上级目录', properties: ['openDirectory', 'createDirectory'] });
    const picked = canceled ? null : filePaths[0] ?? null;
    if (action === 'restore' && picked && portableResources) {
      guardRestoreParent(portableResources, picked);
    }
    return picked;
  };
}
