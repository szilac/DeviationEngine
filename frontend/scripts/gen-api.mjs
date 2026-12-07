import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import process from 'node:process';

const python = process.platform === 'win32' ? 'venv/Scripts/python.exe' : 'venv/bin/python';
const backend = new URL('../../backend/', import.meta.url);

const result = spawnSync(
  fileURLToPath(new URL(python, backend)),
  [fileURLToPath(new URL('scripts/export_openapi.py', backend)), '--types'],
  { stdio: 'inherit' },
);

if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
