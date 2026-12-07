import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { DEFAULT_DATABASE_URL, redactDatabaseUrl } from './db.mjs';

const LIB_DIR = path.dirname(fileURLToPath(import.meta.url));
export const REPO_ROOT = path.resolve(LIB_DIR, '../../..');
export const ENTRY_PATH = path.join(REPO_ROOT, 'dist/server/entry.mjs');
export const DEFAULT_HOST = '127.0.0.1';
export const DEFAULT_PORT = Number(process.env.E2E_PORT || 4730);
export const DEFAULT_SITE_URL = 'https://thelongroadcricket.com';

const MAX_LOG_CHARS = 65_536;
const activeChildren = new Set();
let guardsInstalled = false;

function installSignalGuards() {
  if (guardsInstalled) return;
  guardsInstalled = true;

  process.on('exit', () => {
    for (const child of activeChildren) {
      try {
        child.kill('SIGKILL');
      } catch {
        // Ignore already-exited processes
      }
    }
  });

  let shuttingDown = false;
  const handleSignal = (signal, exitCode) => {
    if (shuttingDown) return;
    shuttingDown = true;
    process.exitCode = exitCode;

    if (activeChildren.size === 0) {
      process.exit(exitCode);
    }

    let finished = false;
    const finalize = () => {
      if (finished) return;
      finished = true;
      clearTimeout(sweep);
      process.exit(exitCode);
    };

    const sweep = setTimeout(() => {
      for (const child of activeChildren) {
        try {
          child.kill('SIGKILL');
        } catch {
          // Ignore
        }
      }
      finalize();
    }, 300);

    for (const child of [...activeChildren]) {
      if (child.exitCode !== null || child.signalCode !== null) {
        activeChildren.delete(child);
        continue;
      }
      child.once('exit', () => {
        activeChildren.delete(child);
        if (activeChildren.size === 0) {
          finalize();
        }
      });
      try {
        child.kill('SIGTERM');
      } catch {
        activeChildren.delete(child);
      }
    }

    if (activeChildren.size === 0) {
      finalize();
    }
  };

  process.once('SIGINT', () => handleSignal('SIGINT', 130));
  process.once('SIGTERM', () => handleSignal('SIGTERM', 143));
}

function appendBounded(current, chunk) {
  const combined = current + chunk;
  if (combined.length <= MAX_LOG_CHARS) return combined;
  return combined.slice(combined.length - MAX_LOG_CHARS);
}

function sleep(ms) {
  return new Promise((resolve) => {
    const t = setTimeout(resolve, ms);
    t.unref?.();
  });
}

/**
 * Verify that `dist/server/entry.mjs` exists before launching SSR servers.
 * @param {string} [repoRoot]
 */
export function assertServerBuilt(repoRoot = REPO_ROOT) {
  const entryPath = path.join(repoRoot, 'dist/server/entry.mjs');
  if (!fs.existsSync(entryPath)) {
    throw Object.assign(
      new Error(
        `Missing ${entryPath} — run "npm run build" before executing E2E tests.`,
      ),
      { code: 'E2E_MISSING_BUILD' },
    );
  }
  return entryPath;
}

/**
 * Verify that a TCP port is currently free on `host` before spawning an SSR server.
 * Prevents accidentally polling a stale process already bound to the port.
 *
 * @param {number} port
 * @param {string} [host]
 */
export function assertPortAvailable(port, host = DEFAULT_HOST) {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.once('error', (err) => {
      reject(
        Object.assign(
          new Error(
            `Port ${host}:${port} is already in use or unavailable (${err.code || err.message})`,
          ),
          { code: 'E2E_PORT_IN_USE', cause: err },
        ),
      );
    });
    srv.once('listening', () => {
      srv.close((closeErr) => {
        if (closeErr) reject(closeErr);
        else resolve(true);
      });
    });
    srv.listen({ port, host, exclusive: true });
  });
}

/**
 * Ask the OS for an ephemeral available TCP port on `host`.
 * @param {string} [host]
 * @returns {Promise<number>}
 */
export function findFreePort(host = DEFAULT_HOST) {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.once('error', reject);
    srv.once('listening', () => {
      const addr = srv.address();
      const port = typeof addr === 'object' && addr ? addr.port : 0;
      srv.close((closeErr) => {
        if (closeErr) reject(closeErr);
        else resolve(port);
      });
    });
    srv.listen({ port: 0, host, exclusive: true });
  });
}

/**
 * Launch an isolated Astro 5 standalone SSR server in either `'live'` or `'seed'` mode.
 *
 * @param {object} [options]
 */
export async function startServer(options = {}) {
  installSignalGuards();

  const mode = options.mode;
  if (mode !== 'live' && mode !== 'seed') {
    throw Object.assign(
      new Error(`Invalid server mode "${mode}"; expected "live" or "seed"`),
      { code: 'E2E_SERVER_CONFIG' },
    );
  }

  const host = options.host || DEFAULT_HOST;
  const port = Number(options.port ?? DEFAULT_PORT);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw Object.assign(
      new Error(`Invalid server port "${options.port}"; expected integer 1..65535`),
      { code: 'E2E_SERVER_CONFIG' },
    );
  }

  const repoRoot = options.repoRoot || REPO_ROOT;
  const entryPath = assertServerBuilt(repoRoot);
  const normalizedSiteUrl = String(options.siteUrl || DEFAULT_SITE_URL).replace(/\/+$/, '');
  const readyTimeoutMs = options.readyTimeoutMs ?? 20_000;
  const pollIntervalMs = options.pollIntervalMs ?? 150;
  const databaseUrl = options.databaseUrl ?? (process.env.DATABASE_URL || DEFAULT_DATABASE_URL);

  const env = {
    ...process.env,
    HOST: host,
    PORT: String(port),
    SITE_URL: normalizedSiteUrl,
    PUBLIC_SITE_URL: normalizedSiteUrl,
  };

  if (mode === 'live') {
    if (!databaseUrl || !String(databaseUrl).trim()) {
      throw Object.assign(new Error('live mode requires a non-empty databaseUrl'), {
        code: 'E2E_SERVER_CONFIG',
      });
    }
    env.DATABASE_URL = String(databaseUrl);
  } else {
    delete env.DATABASE_URL;
  }

  await assertPortAvailable(port, host);

  const child = spawn(process.execPath, [entryPath], {
    cwd: repoRoot,
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  activeChildren.add(child);

  let stdout = '';
  let stderr = '';
  let exited = false;
  let exitCode = null;
  let exitSignal = null;
  let spawnError = null;

  child.stdout?.setEncoding('utf8');
  child.stderr?.setEncoding('utf8');
  child.stdout?.on('data', (chunk) => {
    stdout = appendBounded(stdout, chunk);
  });
  child.stderr?.on('data', (chunk) => {
    stderr = appendBounded(stderr, chunk);
  });
  child.on('error', (err) => {
    spawnError = err;
  });
  child.on('exit', (code, signal) => {
    exited = true;
    exitCode = code;
    exitSignal = signal;
    activeChildren.delete(child);
  });

  let stopPromise = null;
  async function stop() {
    if (stopPromise) return stopPromise;
    stopPromise = (async () => {
      if (exited || child.exitCode !== null || child.signalCode !== null) {
        activeChildren.delete(child);
        return { exitCode: child.exitCode ?? exitCode, signal: child.signalCode ?? exitSignal };
      }

      const waitForExit = (timeoutMs) =>
        new Promise((resolve) => {
          if (exited || child.exitCode !== null || child.signalCode !== null) {
            resolve(true);
            return;
          }
          let done = false;
          const finish = (ok) => {
            if (done) return;
            done = true;
            clearTimeout(timer);
            child.off('exit', onExit);
            resolve(ok);
          };
          const onExit = () => finish(true);
          const timer = setTimeout(() => finish(false), timeoutMs);
          timer.unref?.();
          child.once('exit', onExit);
        });

      try {
        child.kill('SIGTERM');
      } catch {
        // Ignore if already dead
      }
      const graceful = await waitForExit(5_000);
      if (!graceful && !exited) {
        try {
          child.kill('SIGKILL');
        } catch {
          // Ignore
        }
        await waitForExit(2_000);
      }

      activeChildren.delete(child);
      return { exitCode: child.exitCode ?? exitCode, signal: child.signalCode ?? exitSignal };
    })();
    return stopPromise;
  }

  const baseUrl = `http://${host}:${port}`;
  const startMs = Date.now();
  let healthz = null;
  let lastPollError = null;

  while (Date.now() - startMs < readyTimeoutMs) {
    if (spawnError) {
      await stop();
      throw Object.assign(
        new Error(`SSR server (${mode}) failed to spawn: ${spawnError.message}`),
        { code: 'E2E_SERVER_CRASH', cause: spawnError },
      );
    }
    if (exited) {
      await stop();
      throw Object.assign(
        new Error(
          `SSR server (${mode}) exited prematurely (code=${exitCode}, signal=${exitSignal}).\n` +
            `stderr: ${stderr.slice(-1500)}\nstdout: ${stdout.slice(-1500)}`,
        ),
        { code: 'E2E_SERVER_CRASH' },
      );
    }

    try {
      const res = await fetch(`${baseUrl}/healthz`, {
        redirect: 'manual',
        signal: AbortSignal.timeout(2_000),
      });
      if (res.status === 200) {
        const parsed = await res.json();
        const ok = parsed?.ok === true;
        const backend = parsed?.backend;
        const backendMatches =
          mode === 'live'
            ? backend === 'postgres'
            : backend === 'seed' || backend === 'pilot-seed';

        if (!ok || !backendMatches) {
          await stop();
          const dbHint =
            mode === 'live' ? ` (databaseUrl=${redactDatabaseUrl(databaseUrl)})` : '';
          throw Object.assign(
            new Error(
              `SSR server (${mode}) /healthz backend mismatch${dbHint}: ` +
                `ok=${JSON.stringify(ok)}, backend=${JSON.stringify(backend)}`,
            ),
            { code: 'E2E_SERVER_BACKEND_MISMATCH', healthz: parsed },
          );
        }
        healthz = parsed;
        break;
      }
      lastPollError = `HTTP ${res.status}`;
    } catch (err) {
      if (err?.code === 'E2E_SERVER_BACKEND_MISMATCH') {
        throw err;
      }
      lastPollError = err.message;
    }

    await sleep(pollIntervalMs);
  }

  if (!healthz) {
    await stop();
    throw Object.assign(
      new Error(
        `SSR server (${mode}) did not become ready at ${baseUrl}/healthz within ${readyTimeoutMs}ms ` +
          `(last error: ${lastPollError}).\nstderr: ${stderr.slice(-1500)}\nstdout: ${stdout.slice(-1500)}`,
      ),
      { code: 'E2E_SERVER_TIMEOUT' },
    );
  }

  return {
    mode,
    host,
    port,
    baseUrl,
    siteUrl: normalizedSiteUrl,
    pid: child.pid,
    healthz,
    getLogs: () => ({ stdout, stderr }),
    stop,
  };
}
