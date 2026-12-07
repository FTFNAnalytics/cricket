export const VALID_TIERS = new Set([1, 2, 3, 4]);
export const VALID_FEATURES = new Set([
  'F1',
  'F2',
  'F3',
  'F4',
  'F5',
  'F6',
  'F7',
  'F8',
  'F9',
  'F10',
]);
export const VALID_MODES = new Set(['live', 'seed']);

const ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{2,}$/;

/**
 * Validate and normalize a single E2E test descriptor.
 *
 * @param {object} spec
 */
export function defineTest(spec) {
  if (!spec || typeof spec !== 'object') {
    throw new TypeError('defineTest expects an object descriptor');
  }

  const { id, tier, feature, title, modes, run, timeoutMs } = spec;

  if (typeof id !== 'string' || !ID_RE.test(id)) {
    throw new Error(`Invalid test id "${id}"; must match ${ID_RE}`);
  }

  if (!Number.isInteger(tier) || !VALID_TIERS.has(tier)) {
    throw new Error(`Test "${id}": invalid tier ${JSON.stringify(tier)}; expected 1..4`);
  }

  let normalizedFeatures;
  if (tier === 1 || tier === 2) {
    if (typeof feature !== 'string' || !VALID_FEATURES.has(feature)) {
      throw new Error(
        `Test "${id}": Tier ${tier} requires a single feature in F1..F10, got ${JSON.stringify(feature)}`,
      );
    }
    normalizedFeatures = [feature];
  } else if (typeof feature === 'string') {
    if (!VALID_FEATURES.has(feature)) {
      throw new Error(`Test "${id}": invalid feature "${feature}"`);
    }
    normalizedFeatures = [feature];
  } else if (Array.isArray(feature) && feature.length > 0) {
    const seen = new Set();
    for (const f of feature) {
      if (typeof f !== 'string' || !VALID_FEATURES.has(f)) {
        throw new Error(`Test "${id}": invalid feature "${f}" in feature array`);
      }
      if (seen.has(f)) {
        throw new Error(`Test "${id}": duplicate feature "${f}" in feature array`);
      }
      seen.add(f);
    }
    normalizedFeatures = [...feature];
  } else {
    throw new Error(
      `Test "${id}": Tier ${tier} requires feature string or non-empty feature array`,
    );
  }

  if (typeof title !== 'string' || title.trim().length < 5) {
    throw new Error(`Test "${id}": title must be a non-empty string (length >= 5)`);
  }

  if (!Array.isArray(modes) || modes.length === 0) {
    throw new Error(`Test "${id}": modes must be a non-empty array`);
  }
  const seenModes = new Set();
  for (const m of modes) {
    if (!VALID_MODES.has(m)) {
      throw new Error(`Test "${id}": invalid mode "${m}"; expected "live" or "seed"`);
    }
    if (seenModes.has(m)) {
      throw new Error(`Test "${id}": duplicate mode "${m}"`);
    }
    seenModes.add(m);
  }

  if (typeof run !== 'function') {
    throw new Error(`Test "${id}": run must be a function`);
  }

  const resolvedTimeout =
    timeoutMs === undefined ? (tier === 4 ? 120_000 : 60_000) : timeoutMs;
  if (!Number.isInteger(resolvedTimeout) || resolvedTimeout <= 0) {
    throw new Error(`Test "${id}": timeoutMs must be a positive integer`);
  }

  return Object.freeze({
    id,
    tier,
    feature: Array.isArray(feature) ? Object.freeze([...feature]) : feature,
    features: Object.freeze(normalizedFeatures),
    title: title.trim(),
    modes: Object.freeze([...modes]),
    timeoutMs: resolvedTimeout,
    run,
  });
}

/**
 * Create an isolated, deterministic E2E test registry.
 */
export function createRegistry() {
  const byId = new Map();
  const list = [];

  function register(spec) {
    const test = defineTest(spec);
    if (byId.has(test.id)) {
      throw new Error(`Duplicate test ID: "${test.id}"`);
    }
    byId.set(test.id, test);
    list.push(test);
    return test;
  }

  function registerAll(specs) {
    if (!Array.isArray(specs)) {
      throw new TypeError('registerAll expects an array of test specs');
    }
    for (const spec of specs) {
      register(spec);
    }
  }

  function all() {
    return [...list];
  }

  function select({ tier = 'all', activeModes = ['live', 'seed'], filterRegex = null } = {}) {
    const selected = [];
    const excluded = [];
    const targetTier = tier === 'all' ? null : Number(tier);

    for (const test of list) {
      const tierOk = targetTier === null || test.tier === targetTier;
      const modeOk = test.modes.some((m) => activeModes.includes(m));
      const filterOk =
        !filterRegex ||
        filterRegex.test(test.id) ||
        filterRegex.test(test.title) ||
        test.features.some((f) => filterRegex.test(f));

      if (tierOk && modeOk && filterOk) {
        selected.push(test);
      } else {
        excluded.push(test);
      }
    }

    return { selected, excluded };
  }

  function summarizeInventory(tests = list) {
    const byTier = {};
    const byTierFeature = {};
    const byMode = { live: 0, seed: 0, dual: 0 };

    for (const t of tests) {
      const tk = String(t.tier);
      byTier[tk] = (byTier[tk] || 0) + 1;
      if (!byTierFeature[tk]) byTierFeature[tk] = {};
      for (const f of t.features) {
        byTierFeature[tk][f] = (byTierFeature[tk][f] || 0) + 1;
      }
      if (t.modes.includes('live') && t.modes.includes('seed')) {
        byMode.dual += 1;
      } else if (t.modes.includes('live')) {
        byMode.live += 1;
      } else if (t.modes.includes('seed')) {
        byMode.seed += 1;
      }
    }

    return {
      total: tests.length,
      byTier,
      byTierFeature,
      byMode,
    };
  }

  return {
    register,
    registerAll,
    all,
    select,
    summarizeInventory,
  };
}

function serializeError(err) {
  if (!err || typeof err !== 'object') {
    return {
      name: 'Error',
      message: String(err),
      stack: null,
      code: null,
      expected: undefined,
      actual: undefined,
    };
  }
  return {
    name: err.name || 'Error',
    message: err.message || String(err),
    stack: typeof err.stack === 'string' ? err.stack : null,
    code: err.code ?? null,
    expected: err.expected,
    actual: err.actual,
  };
}

function runWithTimeout(fn, ctx, timeoutMs, id, mode) {
  let timer;
  const timeoutPromise = new Promise((_, reject) => {
    timer = setTimeout(() => {
      reject(
        Object.assign(
          new Error(`Test "${id}" (${mode}) timed out after ${timeoutMs}ms`),
          { code: 'E2E_TEST_TIMEOUT' },
        ),
      );
    }, timeoutMs);
  });

  return Promise.race([
    Promise.resolve().then(() => fn(ctx)),
    timeoutPromise,
  ]).finally(() => {
    clearTimeout(timer);
  });
}

function bumpBucket(map, key, passed) {
  if (!map[key]) {
    map[key] = { executed: 0, passed: 0, failed: 0 };
  }
  map[key].executed += 1;
  if (passed) map[key].passed += 1;
  else map[key].failed += 1;
}

/**
 * Execute selected tests sequentially per active mode with per-test timeout & error isolation.
 * Excluded tests are NEVER counted in `executed` or `passed`.
 */
export async function executeTests({
  tests,
  activeModes,
  contextByMode,
  totalRegistered = tests.length,
  config = {},
  onTestComplete = null,
}) {
  const suiteStart = Date.now();
  const results = [];
  const byTier = {};
  const byFeature = {};
  const byMode = {};
  const executedTestIds = new Set();

  let passed = 0;
  let failed = 0;

  for (const mode of activeModes) {
    const ctx = contextByMode[mode];
    for (const test of tests) {
      if (!test.modes.includes(mode)) continue;

      executedTestIds.add(test.id);
      const t0 = Date.now();
      let status = 'pass';
      let error = null;

      try {
        await runWithTimeout(test.run, ctx, test.timeoutMs, test.id, mode);
      } catch (err) {
        status = 'fail';
        error = serializeError(err);
      }

      const durationMs = Date.now() - t0;
      const ok = status === 'pass';
      if (ok) passed += 1;
      else failed += 1;

      bumpBucket(byTier, String(test.tier), ok);
      bumpBucket(byMode, mode, ok);
      for (const f of test.features) {
        bumpBucket(byFeature, f, ok);
      }

      const record = {
        id: test.id,
        tier: test.tier,
        feature: test.feature,
        features: [...test.features],
        title: test.title,
        mode,
        status,
        durationMs,
        error,
      };
      results.push(record);

      if (typeof onTestComplete === 'function') {
        onTestComplete(record);
      }
    }
  }

  const executed = results.length;
  const excluded = Math.max(0, totalRegistered - executedTestIds.size);

  return {
    schemaVersion: '1.0',
    timestamp: new Date().toISOString(),
    config,
    summary: {
      registered: totalRegistered,
      executed,
      passed,
      failed,
      excluded,
      durationMs: Date.now() - suiteStart,
    },
    byTier,
    byFeature,
    byMode,
    results,
  };
}

function pad(str, width, align = 'left') {
  const s = String(str);
  if (s.length >= width) return s;
  const diff = width - s.length;
  return align === 'right' ? ' '.repeat(diff) + s : s + ' '.repeat(diff);
}

function pct(passed, executed) {
  if (!executed) return '0.0%';
  return `${((passed / executed) * 100).toFixed(1)}%`;
}

/**
 * Format a crisp human-readable terminal summary table and failure digest.
 */
export function formatSummaryTable(report) {
  const lines = [];
  lines.push('');
  lines.push('=== E2E Summary By Tier ===');
  lines.push(
    `${pad('Tier', 8)} | ${pad('Executed', 8, 'right')} | ${pad('Passed', 8, 'right')} | ${pad('Failed', 8, 'right')} | ${pad('Pass Rate', 9, 'right')}`,
  );
  lines.push('-'.repeat(53));
  for (const tierKey of Object.keys(report.byTier).sort((a, b) => Number(a) - Number(b))) {
    const b = report.byTier[tierKey];
    lines.push(
      `${pad(`Tier ${tierKey}`, 8)} | ${pad(b.executed, 8, 'right')} | ${pad(b.passed, 8, 'right')} | ${pad(b.failed, 8, 'right')} | ${pad(pct(b.passed, b.executed), 9, 'right')}`,
    );
  }

  lines.push('');
  lines.push('=== E2E Summary By Feature ===');
  lines.push(
    `${pad('Feature', 8)} | ${pad('Executed', 8, 'right')} | ${pad('Passed', 8, 'right')} | ${pad('Failed', 8, 'right')}`,
  );
  lines.push('-'.repeat(41));
  const featureOrder = ['F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9', 'F10'];
  for (const f of featureOrder) {
    const b = report.byFeature[f];
    if (!b) continue;
    lines.push(
      `${pad(f, 8)} | ${pad(b.executed, 8, 'right')} | ${pad(b.passed, 8, 'right')} | ${pad(b.failed, 8, 'right')}`,
    );
  }

  lines.push('');
  lines.push('=== E2E Summary By Mode ===');
  lines.push(
    `${pad('Mode', 8)} | ${pad('Executed', 8, 'right')} | ${pad('Passed', 8, 'right')} | ${pad('Failed', 8, 'right')}`,
  );
  lines.push('-'.repeat(41));
  for (const m of Object.keys(report.byMode)) {
    const b = report.byMode[m];
    lines.push(
      `${pad(m, 8)} | ${pad(b.executed, 8, 'right')} | ${pad(b.passed, 8, 'right')} | ${pad(b.failed, 8, 'right')}`,
    );
  }

  const s = report.summary;
  lines.push('');
  lines.push(
    `TOTAL: Executed=${s.executed}  Passed=${s.passed}  Failed=${s.failed}  ` +
      `Excluded=${s.excluded}  Registered=${s.registered}  Duration=${(s.durationMs / 1000).toFixed(2)}s`,
  );

  const failures = report.results.filter((r) => r.status === 'fail');
  if (failures.length > 0) {
    lines.push('');
    lines.push(`=== Failure Digest (${failures.length}) ===`);
    for (const r of failures) {
      const firstLine = String(r.error?.message || 'Unknown error').split('\n')[0];
      lines.push(`  - ${r.id} [${r.mode}] — ${r.title}: ${firstLine}`);
    }
  }

  return lines.join('\n');
}

/**
 * Format tabular listing for `--list` mode.
 */
export function formatListTable(tests, inventory) {
  const lines = [];
  lines.push(
    `${pad('ID', 12)} | ${pad('Tier', 4)} | ${pad('Feature', 9)} | ${pad('Modes', 10)} | Title`,
  );
  lines.push('-'.repeat(96));
  for (const t of tests) {
    const featStr = t.features.join(',');
    const modeStr = t.modes.join(',');
    lines.push(
      `${pad(t.id, 12)} | ${pad(`T${t.tier}`, 4)} | ${pad(featStr, 9)} | ${pad(modeStr, 10)} | ${t.title}`,
    );
  }

  lines.push('');
  lines.push(`Total Listed: ${inventory.total}`);
  for (const tk of Object.keys(inventory.byTier).sort((a, b) => Number(a) - Number(b))) {
    const featCounts = inventory.byTierFeature[tk] || {};
    const breakdown = ['F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9', 'F10']
      .filter((f) => featCounts[f])
      .map((f) => `${f}:${featCounts[f]}`)
      .join(' ');
    lines.push(`  Tier ${tk}: ${inventory.byTier[tk]} (${breakdown})`);
  }
  lines.push(
    `  Mode Split: live-only=${inventory.byMode.live}, seed-only=${inventory.byMode.seed}, dual=${inventory.byMode.dual}`,
  );
  return lines.join('\n');
}
