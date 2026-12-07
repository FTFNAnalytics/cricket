#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import * as cliLib from './lib/cli.mjs';
import { DEFAULT_DATABASE_URL, createReadOnlyDb } from './lib/db.mjs';
import * as fixturesLib from './lib/fixtures.mjs';
import * as httpLib from './lib/http.mjs';
import {
  createRegistry,
  executeTests,
  formatListTable,
  formatSummaryTable,
} from './lib/registry.mjs';
import { DEFAULT_PORT, assertServerBuilt, startServer } from './lib/server.mjs';

const E2E_DIR = path.dirname(fileURLToPath(import.meta.url));

const TIER_FILES = [
  { tier: 1, file: 'tier1_features.mjs' },
  { tier: 2, file: 'tier2_boundaries.mjs' },
  { tier: 3, file: 'tier3_combinations.mjs' },
  { tier: 4, file: 'tier4_scenarios.mjs' },
];

const USAGE_TEXT = `Usage: node tests/e2e/run-e2e.mjs [options]

Options:
  --tier <1|2|3|4|all>        Tier to execute (default: all)
  --mode <live|seed|both>     Server backend mode (default: both)
  --port <n>                  Base port for isolated SSR servers (default: E2E_PORT || 4730)
  --database-url <uri>        PostgreSQL URI for live mode (default: DATABASE_URL || local longroad_cricket)
  --filter <regex>            Case-insensitive regex filtering id, title, or feature
  --json <path>               Write structured JSON report to path
  --list                      List matching tests and counts without starting servers or DB
  --help, -h                  Print this help message

Exit Codes:
  0  All executed tests passed (or --help / --list succeeded)
  1  One or more executed tests failed
  2  Invalid CLI usage, missing dist/server/entry.mjs, missing tier module, 0 matches, or infra startup failure
`;

function cliError(message) {
  return Object.assign(new Error(message), { exitCode: 2, code: 'E2E_CLI_USAGE' });
}

/**
 * Parse CLI arguments (`--flag value` and `--flag=value`).
 * Throws an Error with `exitCode = 2` on invalid/unknown flags or values.
 *
 * @param {string[]} argv
 */
export function parseCliArgs(argv) {
  const opts = {
    tier: 'all',
    mode: 'both',
    port: Number(process.env.E2E_PORT || DEFAULT_PORT),
    databaseUrl: process.env.DATABASE_URL || DEFAULT_DATABASE_URL,
    filter: null,
    filterRaw: null,
    json: null,
    list: false,
    help: false,
  };

  let i = 0;
  while (i < argv.length) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') {
      opts.help = true;
      i += 1;
      continue;
    }
    if (arg === '--list') {
      opts.list = true;
      i += 1;
      continue;
    }

    if (!arg.startsWith('--')) {
      throw cliError(`Unexpected positional argument: "${arg}"`);
    }

    const KNOWN_VALUE_FLAGS = new Set([
      '--tier',
      '--mode',
      '--port',
      '--database-url',
      '--filter',
      '--json',
    ]);

    let flag;
    let value;
    const eqIdx = arg.indexOf('=');
    if (eqIdx !== -1) {
      flag = arg.slice(0, eqIdx);
      if (!KNOWN_VALUE_FLAGS.has(flag)) {
        throw cliError(`Unknown flag "${flag}"`);
      }
      value = arg.slice(eqIdx + 1);
      i += 1;
    } else {
      flag = arg;
      if (!KNOWN_VALUE_FLAGS.has(flag)) {
        throw cliError(`Unknown flag "${flag}"`);
      }
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) {
        throw cliError(`Missing value for flag "${flag}"`);
      }
      value = argv[i + 1];
      i += 2;
    }

    switch (flag) {
      case '--tier': {
        if (!['1', '2', '3', '4', 'all'].includes(value)) {
          throw cliError(`Invalid --tier "${value}"; expected 1, 2, 3, 4, or all`);
        }
        opts.tier = value;
        break;
      }
      case '--mode': {
        if (!['live', 'seed', 'both'].includes(value)) {
          throw cliError(`Invalid --mode "${value}"; expected live, seed, or both`);
        }
        opts.mode = value;
        break;
      }
      case '--port': {
        if (!/^\d+$/.test(value)) {
          throw cliError(`Invalid --port "${value}"; expected integer 1..65535`);
        }
        const parsedPort = Number(value);
        if (!Number.isInteger(parsedPort) || parsedPort < 1 || parsedPort > 65535) {
          throw cliError(`Invalid --port "${value}"; expected integer 1..65535`);
        }
        opts.port = parsedPort;
        break;
      }
      case '--database-url': {
        if (!value.trim()) {
          throw cliError('--database-url must be a non-empty PostgreSQL URI');
        }
        opts.databaseUrl = value;
        break;
      }
      case '--filter': {
        if (!value) {
          throw cliError('--filter must be a non-empty regular expression');
        }
        try {
          opts.filter = new RegExp(value, 'i');
          opts.filterRaw = value;
        } catch (err) {
          throw cliError(`Invalid --filter regex "${value}": ${err.message}`);
        }
        break;
      }
      case '--json': {
        if (!value.trim()) {
          throw cliError('--json must be a non-empty file path');
        }
        opts.json = value;
        break;
      }
      default:
        throw cliError(`Unknown flag "${flag}"`);
    }
  }

  if (!Number.isInteger(opts.port) || opts.port < 1 || opts.port > 65535) {
    throw cliError(`Invalid port "${opts.port}"; expected integer 1..65535`);
  }
  if (opts.mode === 'both' && opts.port > 65534) {
    throw cliError(
      `Invalid --port ${opts.port} for --mode both; port must be <= 65534 so seed server can bind port+1`,
    );
  }

  return opts;
}

async function loadTierModules() {
  const registry = createRegistry();
  const loadedTiers = [];

  for (const entry of TIER_FILES) {
    const fullPath = path.join(E2E_DIR, entry.file);
    if (!fs.existsSync(fullPath)) {
      throw Object.assign(
        new Error(
          `Missing required E2E tier module: tests/e2e/${entry.file} (Tier ${entry.tier})`,
        ),
        { exitCode: 2, code: 'E2E_MISSING_TIER' },
      );
    }

    const mod = await import(pathToFileURL(fullPath).href);
    const specs = mod.tests ?? mod.default;
    if (!Array.isArray(specs) || specs.length === 0) {
      throw Object.assign(
        new Error(
          `Module tests/e2e/${entry.file} must export a non-empty array as "tests" or default`,
        ),
        { exitCode: 2, code: 'E2E_INVALID_TIER_MODULE' },
      );
    }

    for (const spec of specs) {
      if (spec?.tier !== entry.tier) {
        throw Object.assign(
          new Error(
            `Module tests/e2e/${entry.file} contains test "${spec?.id}" with tier=${spec?.tier} (expected ${entry.tier})`,
          ),
          { exitCode: 2, code: 'E2E_TIER_MISMATCH' },
        );
      }
    }

    registry.registerAll(specs);
    loadedTiers.push(entry.tier);
  }

  return { registry, loadedTiers };
}

function writeJsonFile(filePath, payload) {
  const resolved = path.resolve(filePath);
  fs.mkdirSync(path.dirname(resolved), { recursive: true });
  fs.writeFileSync(resolved, `${JSON.stringify(payload, null, 2)}\n`, 'utf8');
}

export async function main(argv = process.argv.slice(2)) {
  let opts;
  try {
    opts = parseCliArgs(argv);
  } catch (err) {
    console.error(`Error: ${err.message}\n`);
    console.error(USAGE_TEXT);
    return 2;
  }

  if (opts.help) {
    console.log(USAGE_TEXT);
    return 0;
  }

  let registry;
  let loadedTiers;
  try {
    ({ registry, loadedTiers } = await loadTierModules());
  } catch (err) {
    console.error(err.code ? `Error (${err.code}): ${err.message}` : `Error: ${err.message}`);
    return err.exitCode || 2;
  }

  const activeModes = opts.mode === 'both' ? ['live', 'seed'] : [opts.mode];
  const allTests = registry.all();
  const { selected } = registry.select({
    tier: opts.tier,
    activeModes,
    filterRegex: opts.filter,
  });

  if (opts.list) {
    const inventory = registry.summarizeInventory(selected);
    console.log(formatListTable(selected, inventory));
    if (opts.json) {
      writeJsonFile(opts.json, {
        schemaVersion: '1.0',
        timestamp: new Date().toISOString(),
        config: {
          tier: opts.tier,
          mode: opts.mode,
          activeModes,
          filter: opts.filterRaw,
          loadedTiers,
        },
        inventory,
        tests: selected.map((t) => ({
          id: t.id,
          tier: t.tier,
          feature: t.feature,
          features: [...t.features],
          title: t.title,
          modes: [...t.modes],
        })),
      });
    }
    return 0;
  }

  // Precondition: Astro build must exist
  try {
    assertServerBuilt();
  } catch (err) {
    console.error(`Error: ${err.message}`);
    return 2;
  }

  const plannedExecutions = activeModes.reduce(
    (acc, m) => acc + selected.filter((t) => t.modes.includes(m)).length,
    0,
  );
  if (plannedExecutions === 0) {
    console.error(
      `Error: No E2E tests matched --tier=${opts.tier} --mode=${opts.mode}` +
        (opts.filterRaw ? ` --filter=${opts.filterRaw}` : ''),
    );
    return 2;
  }

  let db = null;
  let liveServer = null;
  let seedServer = null;

  try {
    const contextByMode = {};
    const needLive = activeModes.includes('live');
    const needSeed = activeModes.includes('seed');

    if (needLive) {
      db = await createReadOnlyDb(opts.databaseUrl);
      liveServer = await startServer({
        mode: 'live',
        port: opts.port,
        databaseUrl: opts.databaseUrl,
      });
      contextByMode.live = {
        mode: 'live',
        baseUrl: liveServer.baseUrl,
        seedBaseUrl: null,
        siteUrl: liveServer.siteUrl,
        db,
        databaseUrl: opts.databaseUrl,
        http: httpLib,
        cli: cliLib,
        fixtures: fixturesLib,
      };
    }

    if (needSeed) {
      const seedPort = opts.mode === 'both' ? opts.port + 1 : opts.port;
      seedServer = await startServer({
        mode: 'seed',
        port: seedPort,
      });
      contextByMode.seed = {
        mode: 'seed',
        baseUrl: seedServer.baseUrl,
        siteUrl: seedServer.siteUrl,
        db: null,
        databaseUrl: null,
        http: httpLib,
        cli: cliLib,
        fixtures: fixturesLib,
      };
      if (contextByMode.live) {
        contextByMode.live.seedBaseUrl = seedServer.baseUrl;
      }
    }

    const report = await executeTests({
      tests: selected,
      activeModes,
      contextByMode,
      totalRegistered: allTests.length,
      config: {
        tier: opts.tier,
        mode: opts.mode,
        activeModes,
        port: opts.port,
        filter: opts.filterRaw,
        loadedTiers,
      },
      onTestComplete: (r) => {
        const tag = r.status === 'pass' ? '[PASS]' : '[FAIL]';
        const suffix =
          r.status === 'fail' && r.error?.message
            ? ` :: ${String(r.error.message).split('\n')[0]}`
            : '';
        console.log(`${tag} ${r.id} (${r.mode}, ${r.durationMs}ms) ${r.title}${suffix}`);
      },
    });

    console.log(formatSummaryTable(report));

    if (opts.json) {
      writeJsonFile(opts.json, report);
    }

    return report.summary.executed > 0 && report.summary.failed === 0 ? 0 : 1;
  } catch (err) {
    console.error(`Infrastructure Error (${err.code || 'FATAL'}): ${err.message}`);
    return 2;
  } finally {
    if (seedServer) {
      try {
        await seedServer.stop();
      } catch (stopErr) {
        console.error(`Warning: failed stopping seed server: ${stopErr.message}`);
      }
    }
    if (liveServer) {
      try {
        await liveServer.stop();
      } catch (stopErr) {
        console.error(`Warning: failed stopping live server: ${stopErr.message}`);
      }
    }
    if (db) {
      try {
        await db.close();
      } catch (closeErr) {
        console.error(`Warning: failed closing read-only DB pool: ${closeErr.message}`);
      }
    }
  }
}

if (path.resolve(process.argv[1] || '') === fileURLToPath(import.meta.url)) {
  const code = await main(process.argv.slice(2));
  process.exit(code);
}
