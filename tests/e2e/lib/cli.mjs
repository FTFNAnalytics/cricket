import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { DEFAULT_DATABASE_URL } from './db.mjs';

const LIB_DIR = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(LIB_DIR, '../../..');
const READ_ONLY_PGOPTIONS = '-c default_transaction_read_only=on';

/**
 * Execute an external CLI command without shell interpolation (`shell: false`).
 * Enforces timeout with `SIGTERM` -> 3s `SIGKILL` fallback and clean timer teardown.
 *
 * @param {string} command
 * @param {string[]} [args]
 * @param {object} [options]
 */
export function runCommand(command, args = [], options = {}) {
  const cwd = options.cwd || REPO_ROOT;
  const timeoutMs = options.timeoutMs ?? 60_000;
  const unsetEnv = Array.isArray(options.unsetEnv) ? options.unsetEnv : [];

  const childEnv = {
    ...process.env,
    ...(options.env || {}),
  };
  for (const key of unsetEnv) {
    delete childEnv[key];
  }

  return new Promise((resolve) => {
    const start = Date.now();
    let stdout = '';
    let stderr = '';
    let timedOut = false;
    let settled = false;
    let killTimer = null;

    const child = spawn(command, args, {
      cwd,
      env: childEnv,
      shell: false,
      stdio: ['ignore', 'pipe', 'pipe'],
    });

    child.stdout?.setEncoding('utf8');
    child.stderr?.setEncoding('utf8');
    child.stdout?.on('data', (chunk) => {
      stdout += chunk;
    });
    child.stderr?.on('data', (chunk) => {
      stderr += chunk;
    });

    const timeoutTimer = setTimeout(() => {
      timedOut = true;
      try {
        child.kill('SIGTERM');
      } catch {
        // Ignore
      }
      killTimer = setTimeout(() => {
        try {
          child.kill('SIGKILL');
        } catch {
          // Ignore
        }
      }, 3_000);
      killTimer.unref?.();
    }, timeoutMs);
    timeoutTimer.unref?.();

    const finish = (exitCode, signal) => {
      if (settled) return;
      settled = true;
      clearTimeout(timeoutTimer);
      if (killTimer) clearTimeout(killTimer);
      resolve({
        command,
        args,
        exitCode,
        signal,
        stdout,
        stderr,
        durationMs: Date.now() - start,
        timedOut,
      });
    };

    child.once('error', (err) => {
      stderr += (stderr ? '\n' : '') + err.message;
      finish(-1, null);
    });

    child.once('close', (code, signal) => {
      finish(code ?? -1, signal ?? null);
    });
  });
}

/**
 * Run `scripts/audit-data-capture.py` strictly under read-only `PGOPTIONS`.
 * @param {object} [options]
 */
export async function runAuditScript({
  databaseUrl = process.env.DATABASE_URL || DEFAULT_DATABASE_URL,
  timeoutMs = 60_000,
} = {}) {
  return runCommand('python3', ['scripts/audit-data-capture.py'], {
    timeoutMs,
    env: {
      DATABASE_URL: databaseUrl,
      PGOPTIONS: READ_ONLY_PGOPTIONS,
    },
  });
}

/**
 * Run Python scraper unit tests (`npm run test:scrapers`).
 * @param {object} [options]
 */
export async function runScraperTests({ timeoutMs = 60_000 } = {}) {
  return runCommand('npm', ['run', 'test:scrapers'], {
    timeoutMs,
    env: {
      PGOPTIONS: READ_ONLY_PGOPTIONS,
    },
  });
}

/**
 * Run web TypeScript unit tests (`npm run test:web`).
 * @param {object} [options]
 */
export async function runWebTests({ timeoutMs = 60_000 } = {}) {
  return runCommand('npm', ['run', 'test:web'], {
    timeoutMs,
    env: {
      PGOPTIONS: READ_ONLY_PGOPTIONS,
    },
  });
}
