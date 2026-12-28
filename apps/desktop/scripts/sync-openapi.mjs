import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import openapiTS, { astToString } from 'openapi-typescript';

const scriptDir = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(scriptDir, '../../..');
const serviceDir = resolve(repoRoot, 'services/quant-engine');
const outputPath = resolve(repoRoot, 'apps/desktop/src/shared/api-types.ts');
const localCommand = process.platform === 'win32' ? 'quant-engine.exe' : 'quant-engine';
const localBinary = resolve(
  serviceDir,
  '.venv',
  process.platform === 'win32' ? 'Scripts' : 'bin',
  localCommand,
);

function exportOpenApi() {
  const command = existsSync(localBinary) ? localBinary : 'uv';
  const args = existsSync(localBinary)
    ? ['export-openapi']
    : ['run', '--no-sync', '--quiet', '--directory', serviceDir, 'quant-engine', 'export-openapi'];
  const result = spawnSync(command, args, {
    cwd: serviceDir,
    encoding: 'utf8',
    maxBuffer: 32 * 1024 * 1024,
    windowsHide: true,
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(result.stderr || `quant-engine export-openapi exited with ${result.status}`);
  }
  return JSON.parse(result.stdout);
}

function assertConcreteResponses(document) {
  const expectedOperations = [
    'listMarketVersions', 'cleanupMarketVersions', 'exportWorkspaceBackup', 'previewWorkspaceBackup', 'restoreWorkspaceBackup',
    'getSystemHealth', 'getSystemStatus', 'getJob', 'cancelJob', 'getDataCoverage',
    'startDataSync', 'getLatestRegime', 'runScreening', 'listScreeningSnapshots',
    'setStrategyArchive', 'setBacktestArchive', 'deleteStrategy', 'deleteBacktest', 'deleteDataSyncRun',
    'getScreeningSnapshot', 'listStrategies', 'startBacktest', 'listBacktests',
    'getBacktestDetail', 'getBacktestNav', 'getBacktestQuantiles', 'listBacktestTrades',
    'listDataSyncRuns', 'getDataSyncRun', 'listJournalTrades', 'getJournalPerformance', 'createJournalTrade',
    'batchCreateJournalTrades', 'updateJournalTrade', 'partialCloseJournalTrade', 'deleteJournalTrade', 'updateScreeningCandidate',
    'listTradingAccounts', 'createTradingAccount', 'updateTradingAccount', 'deleteTradingAccount',
    'listAccountCashFlows', 'createAccountCashFlow', 'calibrateTradingAccount', 'deleteAccountCashFlow', 'claimUnassignedTrades',
    'listStockDirectory', 'getStockDailyRecords', 'getStockBars', 'getStockAttribution', 'getStrategyDetail', 'validateStrategy',
    'createStrategy', 'updateStrategy',
  ];
  const closedOperations = new Set([
    'listMarketVersions', 'cleanupMarketVersions', 'exportWorkspaceBackup', 'previewWorkspaceBackup', 'restoreWorkspaceBackup',
    'setStrategyArchive', 'setBacktestArchive', 'deleteStrategy', 'deleteBacktest', 'deleteDataSyncRun',
    'listDataSyncRuns', 'getDataSyncRun', 'listJournalTrades', 'getJournalPerformance', 'createJournalTrade',
    'batchCreateJournalTrades', 'updateJournalTrade', 'partialCloseJournalTrade', 'deleteJournalTrade', 'updateScreeningCandidate',
    'listTradingAccounts', 'createTradingAccount', 'updateTradingAccount', 'deleteTradingAccount',
    'listAccountCashFlows', 'createAccountCashFlow', 'calibrateTradingAccount', 'deleteAccountCashFlow', 'claimUnassignedTrades',
    'listStockDirectory', 'getStockDailyRecords', 'getStockBars', 'getStockAttribution', 'getStrategyDetail', 'validateStrategy',
    'createStrategy', 'updateStrategy',
  ]);
  const createdOperations = new Set([
    'createJournalTrade', 'batchCreateJournalTrades', 'createStrategy',
    'createTradingAccount', 'createAccountCashFlow', 'calibrateTradingAccount',
  ]);
  const found = new Set();
  for (const pathItem of Object.values(document.paths ?? {})) {
    for (const operation of Object.values(pathItem ?? {})) {
      if (!operation || typeof operation !== 'object' || !('operationId' in operation)) continue;
      if (found.has(operation.operationId)) {
        throw new Error(`Duplicate OpenAPI operationId: ${operation.operationId}`);
      }
      found.add(operation.operationId);
      const responses = operation.responses ?? {};
      const success = responses['200'] ?? responses['201'] ?? responses['202'];
      const schema = success?.content?.['application/json']?.schema;
      if (!schema || typeof schema !== 'object' || !('$ref' in schema)) {
        throw new Error(`${operation.operationId} has no concrete success response schema`);
      }
      const schemaName = schema.$ref.split('/').at(-1);
      if (!schemaName || !document.components?.schemas?.[schemaName]?.properties) {
        throw new Error(`${operation.operationId} response schema has no concrete fields`);
      }
      if (
        closedOperations.has(operation.operationId)
        && document.components.schemas[schemaName].additionalProperties !== false
      ) {
        throw new Error(`${operation.operationId} response schema must be closed`);
      }
      if (createdOperations.has(operation.operationId) && !responses['201']) {
        throw new Error(`${operation.operationId} must declare HTTP 201`);
      }
    }
  }
  const missing = expectedOperations.filter((operationId) => !found.has(operationId));
  if (missing.length > 0) throw new Error(`OpenAPI is missing operations: ${missing.join(', ')}`);
  if (found.size !== expectedOperations.length) {
    throw new Error(`Expected ${expectedOperations.length} operations, received ${found.size}`);
  }
  return found.size;
}

const args = process.argv.slice(2);
if (args.length && (args.length !== 1 || args[0] !== '--check')) {
  throw new Error('Usage: node scripts/sync-openapi.mjs [--check]');
}

const document = exportOpenApi();
const count = assertConcreteResponses(document);
const generated = astToString(await openapiTS(document));
if (generated.includes('Record<string, unknown>')) {
  throw new Error('Generated OpenAPI response types contain an untyped Record<string, unknown>');
}
if (args[0] === '--check') {
  // Git may check out CRLF on Windows. Do not normalize any other changes.
  const current = existsSync(outputPath) ? readFileSync(outputPath, 'utf8') : '';
  if (current.replaceAll('\r\n', '\n') !== generated.replaceAll('\r\n', '\n')) {
    throw new Error('Missing or stale api-types.ts. Run pnpm --filter @tideseeker/desktop run sync:openapi and review the diff.');
  }
  console.log(`Verified ${count} concrete API operation types`);
} else {
  mkdirSync(dirname(outputPath), { recursive: true });
  writeFileSync(outputPath, generated, 'utf8');
  console.log(`Generated ${count} concrete API operation types at ${outputPath}`);
}
