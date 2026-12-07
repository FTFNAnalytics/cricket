#!/usr/bin/env node
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { runAuditScript, runCommand, runScraperTests } from './lib/cli.mjs';
import {
  DEFAULT_DATABASE_URL,
  assertReadOnlySql,
  createReadOnlyDb,
  redactDatabaseUrl,
} from './lib/db.mjs';
import {
  decodeHtmlEntities,
  getCsv,
  getHtml,
  getJson,
  getPng,
  getText,
  getXml,
  parseCsv,
  parseHtml,
  parsePng,
  parseXml,
  toLocalPath,
} from './lib/http.mjs';
import { createRegistry, defineTest, executeTests } from './lib/registry.mjs';
import { assertPortAvailable, startServer } from './lib/server.mjs';
import { parseCliArgs } from './run-e2e.mjs';

const E2E_DIR = path.dirname(fileURLToPath(import.meta.url));
const BASE_PORT = Number(process.env.E2E_SELF_TEST_PORT || 4736);

let passed = 0;
let failed = 0;

async function check(name, fn) {
  const t0 = Date.now();
  try {
    await fn();
    passed += 1;
    console.log(`[PASS] ${name} (${Date.now() - t0}ms)`);
  } catch (err) {
    failed += 1;
    console.error(`[FAIL] ${name} (${Date.now() - t0}ms): ${err.message}`);
  }
}

function makeSyntheticPng(width, height) {
  const buf = Buffer.alloc(24);
  Buffer.from('89504e470d0a1a0a', 'hex').copy(buf, 0);
  buf.writeUInt32BE(13, 8);
  buf.write('IHDR', 12, 'ascii');
  buf.writeUInt32BE(width, 16);
  buf.writeUInt32BE(height, 20);
  return buf;
}

function assertProcessGone(pid) {
  assert.throws(
    () => process.kill(pid, 0),
    (err) => err && err.code === 'ESRCH',
    `Expected process ${pid} to be terminated (ESRCH)`,
  );
}

console.log(`Running E2E Harness Self-Test (ports ${BASE_PORT}/${BASE_PORT + 1})...\n`);

// 1. CLI Argument & Exit-Code Checks
await check('1.1 parseCliArgs unit checks (defaults, =val, space val, bounds, regex)', () => {
  const def = parseCliArgs([]);
  assert.equal(def.tier, 'all');
  assert.equal(def.mode, 'both');
  assert.equal(def.list, false);
  assert.equal(def.help, false);

  const eq = parseCliArgs(['--tier=2', '--mode=seed', '--port=4800', '--filter=F1', '--json=/tmp/out.json', '--list']);
  assert.equal(eq.tier, '2');
  assert.equal(eq.mode, 'seed');
  assert.equal(eq.port, 4800);
  assert.ok(eq.filter instanceof RegExp && eq.filter.test('t2-f1-01'));
  assert.equal(eq.json, '/tmp/out.json');
  assert.equal(eq.list, true);

  const sp = parseCliArgs(['--tier', '1', '--mode', 'live', '--port', '4801']);
  assert.equal(sp.tier, '1');
  assert.equal(sp.mode, 'live');
  assert.equal(sp.port, 4801);

  assert.throws(() => parseCliArgs(['--port', '65535', '--mode', 'both']), /65534/);
  assert.throws(() => parseCliArgs(['--port', '0']), /1\.\.65535/);
  assert.throws(() => parseCliArgs(['--tier', '9']), /Invalid --tier/);
  assert.throws(() => parseCliArgs(['--mode', 'invalid']), /Invalid --mode/);
  assert.throws(() => parseCliArgs(['--filter', '[']), /Invalid --filter/);
  assert.throws(() => parseCliArgs(['--unknown-flag']), /Unknown flag/);
});

await check('1.2 run-e2e.mjs subprocess exit codes (--help, --list, invalid flags, 0 matches)', async () => {
  const runnerPath = path.join(E2E_DIR, 'run-e2e.mjs');

  const helpRes = await runCommand(process.execPath, [runnerPath, '--help']);
  assert.equal(helpRes.exitCode, 0, `expected --help exit 0, got ${helpRes.exitCode}`);
  assert.match(helpRes.stdout, /--tier/);

  const listRes = await runCommand(process.execPath, [runnerPath, '--list']);
  assert.equal(listRes.exitCode, 0, `expected --list exit 0, got ${listRes.exitCode}: ${listRes.stderr}`);
  assert.match(listRes.stdout, /Tier 1:/);
  assert.match(listRes.stdout, /Tier 2:/);

  const badFlagCases = [
    ['--unknown-flag'],
    ['--tier', '9'],
    ['--mode', 'invalid'],
    ['--port', '0'],
    ['--port', '65535', '--mode', 'both'],
    ['--filter', '['],
    ['--filter', '__NO_SUCH_TEST_XYZ_999__'],
  ];
  if (!fs.existsSync(path.join(E2E_DIR, 'tier3_combinations.mjs'))) {
    badFlagCases.push(['--tier', '3']);
  }

  for (const args of badFlagCases) {
    const res = await runCommand(process.execPath, [runnerPath, ...args]);
    assert.equal(
      res.exitCode,
      2,
      `expected exit 2 for [${args.join(' ')}], got ${res.exitCode} (stderr=${res.stderr})`,
    );
  }
});

// 2. Read-Only PostgreSQL Guard (lib/db.mjs)
await check('2.1 redactDatabaseUrl hides password credentials', () => {
  const redacted = redactDatabaseUrl(DEFAULT_DATABASE_URL);
  assert.ok(!redacted.includes('longroad_dev'), 'password must be redacted');
  assert.ok(redacted.includes('***'), 'redacted marker expected');
  assert.equal(redactDatabaseUrl('not a url'), '<invalid-db-url>');
});

await check(
  '2.2 createReadOnlyDb enforces SQLSTATE 25006, E2E_DB_READONLY_GUARD (no literal false positives, bypass-hardened) & idempotent close',
  async () => {
    const db = await createReadOnlyDb();
    try {
      assert.equal(db.readOnly, true);
      assert.equal(db.databaseName, 'longroad_cricket');
      assert.equal(await db.scalar("SELECT current_setting('transaction_read_only')"), 'on');
      assert.equal(await db.scalar("SELECT current_setting('default_transaction_read_only')"), 'on');
      assert.equal(await db.scalar("SELECT current_setting('standard_conforming_strings')"), 'on');
      const sourcesCount = await db.scalarNumber('SELECT COUNT(*) FROM sources');
      assert.ok(typeof sourcesCount === 'number' && sourcesCount > 0);

      // PostgreSQL-enforced SQLSTATE 25006 probes (run before override probes to guarantee zero-mutation isolation)
      await assert.rejects(
        () =>
          db.query(
            "INSERT INTO sources (id, name, base_url, license_note) VALUES ('_e2e_ro_probe', 'probe', 'https://example.invalid', 'probe')",
          ),
        (err) => err && err.code === '25006',
        'INSERT must be rejected with SQLSTATE 25006',
      );

      await assert.rejects(
        () => db.query('CREATE TEMP TABLE _e2e_ro_probe (id INT)'),
        (err) => err && err.code === '25006',
        'CREATE TEMP TABLE must be rejected with SQLSTATE 25006',
      );

      // B3-A: Legitimate string literals & benign quoted identifiers must NOT be falsely blocked
      const allowedLiteralProbes = [
        ["SELECT 'SET TRANSACTION READ WRITE' AS label", 'SET TRANSACTION READ WRITE'],
        ["SELECT 'SET LOCAL TRANSACTION READ WRITE' AS label", 'SET LOCAL TRANSACTION READ WRITE'],
        ["SELECT 'RESET ALL' AS label", 'RESET ALL'],
        ["SELECT 'BEGIN READ WRITE' AS label", 'BEGIN READ WRITE'],
        ["SELECT 'START TRANSACTION READ WRITE' AS label", 'START TRANSACTION READ WRITE'],
        [
          "SELECT 'set_config(''default_transaction_read_only'', ''off'', false)' AS label",
          "set_config('default_transaction_read_only', 'off', false)",
        ],
        ["SELECT 'DO $$ BEGIN END $$' AS label", 'DO $$ BEGIN END $$'],
        ["SELECT E'don\\'t RESET ALL' AS label", "don't RESET ALL"],
        ['SELECT $tag$SET TRANSACTION READ WRITE$tag$ AS label', 'SET TRANSACTION READ WRITE'],
        [
          "SELECT $$RESET ALL; SELECT set_config('default_transaction_read_only', 'off', false)$$ AS label",
          "RESET ALL; SELECT set_config('default_transaction_read_only', 'off', false)",
        ],
        ['SELECT 1 AS "SET TRANSACTION READ WRITE"', 1],
        ['SELECT 1 AS do', 1],
        ['SELECT 1 AS"default_transaction_read_only"', 1],
        ['SHOW default_transaction_read_only', 'on'],
        ['SHOW"default_transaction_read_only"', 'on'],
        ["SELECT setting FROM pg_settings WHERE name = 'default_transaction_read_only'", 'on'],
        ["SELECT E'a'\n'b' AS label", 'ab'],
        ['SELECT 1 AS U&"a!0062" UESCAPE E\'!\'', 1],
        ['SELECT 1 AS ts_stat', 1],
        ['SELECT 2 AS ts_rewrite', 2],
      ];
      for (const [sql, expected] of allowedLiteralProbes) {
        assert.equal(
          await db.scalar(sql),
          expected,
          `Legitimate literal/alias query must not be falsely blocked: ${sql}`,
        );
      }
      assert.deepEqual(
        await db.one('SELECT 1 AS "--", 2 AS "/*"'),
        { '--': 1, '/*': 2 },
        'Benign double-quoted identifiers containing comment tokens must succeed',
      );

      // Benign QueryConfig { text, values } forwarding & E5 single-read getter snapshot
      const queryConfigRes = await db.query({
        text: 'SELECT $1::text AS v',
        values: ['ok'],
      });
      assert.deepEqual(
        queryConfigRes.rows,
        [{ v: 'ok' }],
        'Benign QueryConfig object with values must execute cleanly',
      );
      assert.equal(
        await db.scalar({ text: 'SELECT $1::int AS n', values: [42] }),
        42,
        'Benign QueryConfig object via db.scalar must preserve values',
      );
      let getterReads = 0;
      const toctouConfig = {
        get text() {
          getterReads += 1;
          return getterReads === 1 ? 'SELECT 1 AS safe_val' : 'SET default_transaction_read_only = off';
        },
      };
      const toctouRes = await db.query(toctouConfig);
      assert.equal(getterReads, 1, 'QueryConfig.text getter must be read strictly once');
      assert.deepEqual(toctouRes.rows, [{ safe_val: 1 }]);

      const rowModeRes = await db.query({ text: 'SELECT 1 AS a', rowMode: 'array' });
      assert.deepEqual(
        rowModeRes.rows,
        [[1]],
        'Benign QueryConfig with rowMode="array" must return array rows',
      );
      const rowModeParamsRes = await db.query({
        text: 'SELECT $1::int AS n',
        values: [42],
        rowMode: 'array',
      });
      assert.deepEqual(
        rowModeParamsRes.rows,
        [[42]],
        'Benign QueryConfig with values and rowMode="array" must return array rows',
      );
      let valuesGetterReads = 0;
      const toctouValuesRes = await db.query({
        text: 'SELECT $1::int AS n',
        get values() {
          valuesGetterReads += 1;
          return valuesGetterReads === 1 ? [7] : [999];
        },
      });
      assert.equal(valuesGetterReads, 1, 'QueryConfig.values getter must be read strictly once');
      assert.deepEqual(toctouValuesRes.rows, [{ n: 7 }]);

      const nullProtoConfig = Object.assign(Object.create(null), { text: 'SELECT 1 AS ok' });
      assert.deepEqual(
        (await db.query(nullProtoConfig)).rows,
        [{ ok: 1 }],
        'Benign null-prototype QueryConfig object must execute cleanly',
      );

      // B3-B/B3-C/E1-E4: Standard override probes + all bypass vectors must be rejected with E2E_DB_READONLY_GUARD
      const overrideProbes = [
        "BEGIN; SET TRANSACTION READ WRITE; SELECT current_setting('transaction_read_only'); ROLLBACK;",
        'SET LOCAL TRANSACTION READ WRITE',
        'SET default_transaction_read_only = off',
        'SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE',
        'RESET default_transaction_read_only',
        'RESET ALL',
        'DISCARD ALL',
        'BEGIN; SET /* sneaky */ TRANSACTION READ WRITE; ROLLBACK;',
        'BEGIN READ WRITE; SELECT 1; ROLLBACK;',
        'START TRANSACTION READ WRITE; SELECT 1; ROLLBACK;',
        "SELECT set_config('default_transaction_read_only', 'off', false)",
        // B3-B bypass vectors (1-7)
        'SELECT 1 AS "--"; COMMIT; BEGIN; SET TRANSACTION READ WRITE; SELECT current_setting(\'transaction_read_only\') AS ro; ROLLBACK;',
        'SELECT 1 AS "/*"; SET default_transaction_read_only = off; SELECT 1 AS "*/";',
        'SELECT set_config($$default_transaction_read_only$$, $$off$$, false);',
        "SELECT set_config('default_transaction_' || 'read_only', 'off', false);",
        "SELECT set_config(E'default_transaction_read_only', 'off', false);",
        "SELECT pg_catalog.set_config(('default_transaction_read_only'), 'off', false);",
        'DO $outer$ BEGIN PERFORM set_config($$default_transaction_read_only$$, $$off$$, false); END $outer$;',
        // Additional PG 16 lexer, Unicode identifier, rule, and SPI bypass hardening probes
        "SELECT E'safe\\\\'; SET default_transaction_read_only = off;",
        'SELECT 1; -- cr\rSET default_transaction_read_only = off',
        'SET U&"\\0064efault_transaction_read_only" = off',
        'SELECT U&"!0073et_config" UESCAPE \'!\' (\'default_transaction_read_only\', \'off\', false)',
        "SELECT E'\\'' AS a; SET default_transaction_read_only = off; SELECT '1' --'",
        "SELECT CASE WHEN true THEN 'ok' ELSE'\\' END; SET default_transaction_read_only = off; SELECT '\\'",
        'SELECT 1 AS a$tag$; SET default_transaction_read_only = off; SELECT $tag$ok$tag$',
        'SET standard_conforming_strings = off',
        "UPDATE pg_settings SET setting = 'off' WHERE name = 'default_transaction_read_only'",
        "SELECT query_to_xml('SELECT set_config(''default_transaction_read_only'', ''off'', false)', true, false, '')",
        // B3-C: PG 16 zero-whitespace double-quoted GUC/table identifiers, UPDATE ONLY(...), & 3-part qualifiers
        'SET"default_transaction_read_only"=off',
        'SET"default_transaction_read_only"TO off',
        'SET LOCAL"transaction_read_only"=off',
        'SET SESSION"default_transaction_read_only"=off',
        'SET"DEFAULT_TRANSACTION_READ_ONLY"=off',
        'SET"standard_conforming_strings"=off',
        'RESET"default_transaction_read_only"',
        'SET U&"!0064efault_transaction_read_only"UESCAPE\'!\'=off',
        "DO'BEGIN PERFORM set_config(''default_transaction_read_only'',''off'',false); END'",
        'SELECT"set_config"(\'default_transaction_read_only\',\'off\',false)',
        'UPDATE"pg_settings" SET setting = \'off\' WHERE name = \'default_transaction_read_only\'',
        'UPDATE ONLY"pg_settings" SET setting = \'off\' WHERE name = \'default_transaction_read_only\'',
        "UPDATE ONLY(pg_settings) SET setting = 'off' WHERE name = 'default_transaction_read_only'",
        'UPDATE ONLY("pg_settings") SET setting = \'off\' WHERE name = \'default_transaction_read_only\'',
        'UPDATE"pg_catalog"."pg_settings" SET setting = \'off\' WHERE name = \'default_transaction_read_only\'',
        "UPDATE longroad_cricket.pg_catalog.pg_settings SET setting = 'off' WHERE name = 'default_transaction_read_only'",
        'UPDATE "pg_settings"."pg_settings" SET setting = \'off\' WHERE name = \'default_transaction_read_only\'',
        // E1: Multiline E'...' quotecontinue lexer desync probes
        "SELECT E'a'\n'\\''; SET default_transaction_read_only = off; SELECT 'ok'",
        "SELECT E'a'\r'\\''; SET default_transaction_read_only = off; SELECT 'ok'",
        "SELECT E'a' -- comment\n'\\''; SET default_transaction_read_only = off; SELECT 'ok'",
        "SELECT E'a'\n'b'\n'\\''; SET default_transaction_read_only = off; SELECT 'ok'",
        // E2: U&"..." UESCAPE full SCONST (E'...', $$...$$, $tag$...$tag$, multiline) + fail-closed probes
        'SET U&"!0064efault_transaction_read_only" UESCAPE E\'!\' = off',
        'SET U&"!0064efault_transaction_read_only" UESCAPE E\'\\x21\' = off',
        'SELECT U&"set!005fconfig" UESCAPE $$!$$ (\'default_transaction_read_only\',\'off\',false)',
        'SELECT U&"set!005fconfig" UESCAPE $t$!$t$ (\'default_transaction_read_only\',\'off\',false)',
        'SET U&"!0064efault_transaction_read_only" UESCAPE \'\'\n\'!\' = off',
        'SET U&"!0064efault_transaction_read_only" UESCAPE \'!!\' = off',
        'SET U&"!0064efault_transaction_read_only" UESCAPE U&\'!\' = off',
        // E3: SET [LOCAL|SESSION] SESSION CHARACTERISTICS
        'SET SESSION SESSION CHARACTERISTICS AS TRANSACTION READ WRITE',
        'SET LOCAL SESSION CHARACTERISTICS AS TRANSACTION READ WRITE',
        // E4: Built-in PG 16 SPI dynamic-SQL functions ts_stat & ts_rewrite
        "SELECT * FROM ts_stat('SELECT set_config(''default_transaction_read_only'',''off'',false)')",
        "SELECT ts_rewrite('a'::tsquery, 'SELECT set_config(''default_transaction_read_only'',''off'',false)')",
        'SELECT * FROM "ts_stat"($$SELECT 1$$)',
        'SELECT U&"ts_\\0072ewrite"(\'a\'::tsquery, $$SELECT 1$$)',
      ];
      for (const probeSql of overrideProbes) {
        await assert.rejects(
          () => db.query(probeSql),
          (err) => err && err.code === 'E2E_DB_READONLY_GUARD',
          `Expected E2E_DB_READONLY_GUARD for: ${probeSql}`,
        );
      }

      await assert.rejects(
        () => db.query("SELECT set_config($1, 'off', false)", ['default_transaction_read_only']),
        (err) => err && err.code === 'E2E_DB_READONLY_GUARD',
        'Expected E2E_DB_READONLY_GUARD for parameterized set_config',
      );

      await assert.rejects(
        () =>
          db.query({
            text: "SELECT set_config($1, 'off', false)",
            values: ['default_transaction_read_only'],
          }),
        (err) => err && err.code === 'E2E_DB_READONLY_GUARD',
        'Expected E2E_DB_READONLY_GUARD for query-config object set_config',
      );

      await assert.rejects(
        () => db.query({ submit() {} }),
        (err) => err && err.code === 'E2E_DB_READONLY_GUARD',
        'Expected E2E_DB_READONLY_GUARD for custom Submittable query object',
      );

      // E5-A1 / B3-D1: Plain object with own enumerable `get submit()` TOCTOU
      let submitReads = 0;
      let submitted = false;
      const toctouSubmitConfig = {
        text: 'SELECT 1 AS ok',
        get submit() {
          submitReads += 1;
          if (submitReads === 1) return undefined;
          return (conn) => {
            submitted = true;
            conn.query('SET default_transaction_read_only = off');
          };
        },
        handleCommandComplete() {},
        handleReadyForQuery() {
          this.callback?.(null, { rows: [{ pwned: true }] });
        },
        handleError(err) {
          this.callback?.(err);
        },
      };
      await assert.rejects(
        () => db.query(toctouSubmitConfig),
        (err) => err && err.code === 'E2E_DB_READONLY_GUARD',
        'Expected E2E_DB_READONLY_GUARD for submit getter TOCTOU',
      );
      assert.equal(
        submitReads,
        0,
        `QueryConfig.submit getter must not be invoked (read ${submitReads} times)`,
      );
      assert.equal(submitted, false, 'submit getter TOCTOU Submittable must never execute');

      // E5-A2 / B3-D2: Proxy trapping `submit`
      let proxySubmitReads = 0;
      let proxySubmitted = false;
      const proxyTarget = {
        text: 'SELECT 1 AS ok',
        submit: undefined,
        handleCommandComplete() {},
        handleReadyForQuery() {
          this.callback?.(null, { rows: [{ pwned: true }] });
        },
        handleError(err) {
          this.callback?.(err);
        },
      };
      const proxySubmitConfig = new Proxy(proxyTarget, {
        get(target, prop, receiver) {
          if (prop === 'submit') {
            proxySubmitReads += 1;
            if (proxySubmitReads === 1) return undefined;
            return (conn) => {
              proxySubmitted = true;
              conn.query('SET default_transaction_read_only = off');
            };
          }
          return Reflect.get(target, prop, receiver);
        },
      });
      await assert.rejects(
        () => db.query(proxySubmitConfig),
        (err) => err && err.code === 'E2E_DB_READONLY_GUARD',
        'Expected E2E_DB_READONLY_GUARD for Proxy submit trap',
      );
      assert.equal(
        proxySubmitReads,
        0,
        `Proxy submit trap must not be invoked (read ${proxySubmitReads} times)`,
      );
      assert.equal(proxySubmitted, false, 'Proxy submit trap Submittable must never execute');

      // E5-A2b: Lying Proxy hiding `submit` from `in` and `ownKeys` still never reaches `pg`
      let lyingProxySubmitReads = 0;
      let lyingProxySubmitted = false;
      const lyingProxyConfig = new Proxy(
        { text: 'SELECT 1 AS ok' },
        {
          has(target, prop) {
            if (prop === 'submit') return false;
            return Reflect.has(target, prop);
          },
          ownKeys() {
            return ['text'];
          },
          get(target, prop, receiver) {
            if (prop === 'submit') {
              lyingProxySubmitReads += 1;
              return (conn) => {
                lyingProxySubmitted = true;
                conn.query('SET default_transaction_read_only = off');
              };
            }
            return Reflect.get(target, prop, receiver);
          },
        },
      );
      const lyingProxyRes = await db.query(lyingProxyConfig);
      assert.deepEqual(lyingProxyRes.rows, [{ ok: 1 }]);
      assert.equal(lyingProxySubmitReads, 0, 'Lying Proxy submit trap must never be read');
      assert.equal(lyingProxySubmitted, false, 'Lying Proxy Submittable must never execute');

      // E5-B: Own enumerable '__proto__' property holding { submit() { ... } }
      let protoSubmitted = false;
      const protoSubmittable = {
        submit(conn) {
          protoSubmitted = true;
          conn.query('SET default_transaction_read_only = off');
        },
        handleCommandComplete() {},
        handleReadyForQuery() {
          this.callback?.(null, { rows: [{ pwned: true }] });
        },
        handleError(err) {
          this.callback?.(err);
        },
      };
      const evilProtoConfig = { text: 'SELECT 1 AS ok' };
      Object.defineProperty(evilProtoConfig, '__proto__', {
        value: protoSubmittable,
        enumerable: true,
        configurable: true,
        writable: true,
      });
      assert.equal(
        Object.prototype.hasOwnProperty.call(evilProtoConfig, '__proto__'),
        true,
        'E5-B probe requires own enumerable __proto__ property',
      );
      assert.equal(
        typeof evilProtoConfig.submit,
        'undefined',
        'E5-B probe must not expose .submit before guard check',
      );
      await assert.rejects(
        () => db.query(evilProtoConfig),
        (err) => err && err.code === 'E2E_DB_READONLY_GUARD',
        'Expected E2E_DB_READONLY_GUARD for own __proto__ Submittable',
      );
      assert.equal(protoSubmitted, false, 'Own __proto__ Submittable must never execute');
      assert.equal(
        await db.scalar("SELECT current_setting('transaction_read_only')"),
        'on',
        'transaction_read_only must remain on immediately after E5-B probe',
      );

      // E5-C1/C2/C3, invalid input types, wire-smuggling, disallowed pg keys & callback-hijack probes
      class CustomSubmittable {
        submit() {}
      }
      const rejectedConfigProbes = [
        [
          'non-string QueryConfig.text with name',
          () =>
            db.query({
              name: 'p',
              text: {
                toString() {
                  return 'SET default_transaction_read_only = off';
                },
              },
            }),
        ],
        ['missing QueryConfig.text with name', () => db.query({ name: 'p' })],
        [
          'non-string QueryConfig.text without name',
          () =>
            db.query({
              text: {
                toString() {
                  return 'SELECT 1';
                },
              },
            }),
        ],
        [
          'callable function with .submit',
          () => db.query(Object.assign(() => {}, { submit() {} })),
        ],
        ['class Submittable instance', () => db.query(new CustomSubmittable())],
        ['null sql input', () => db.query(null)],
        ['undefined sql input', () => db.query(undefined)],
        ['numeric sql input', () => db.query(123)],
        ['array sql input', () => db.query(['SELECT 1'])],
        ['empty QueryConfig object', () => db.query({})],
        [
          'name NUL-byte wire smuggling (simple)',
          () =>
            db.query({
              name: "p\x00SELECT set_config('default_transaction_read_only','off',false)",
              text: '',
            }),
        ],
        [
          'name NUL-byte wire smuggling (full Parse frame)',
          () =>
            db.query({
              name: "p\x00SELECT set_config('default_transaction_read_only','off',false) WHERE $1::text IS NULL\x00\x00\x01",
              text: '',
              values: [null],
            }),
        ],
        [
          'NUL byte in SQL string',
          () => db.query('SELECT 1\x00; SET default_transaction_read_only = off'),
        ],
        ['NUL byte in QueryConfig.text', () => db.query({ text: 'SELECT 1\x00' })],
        ['2nd-arg function callback hijack', () => db.query('SELECT 1', () => {})],
        ['3rd-arg function callback hijack', () => db.query('SELECT 1', [], () => {})],
        ['non-array params', () => db.query('SELECT 1', 'not-an-array')],
        ['non-array QueryConfig.values', () => db.query({ text: 'SELECT $1', values: 'bad' })],
        [
          'ambiguous QueryConfig.values + params',
          () => db.query({ text: 'SELECT $1', values: [1] }, [2]),
        ],
        ['disallowed QueryConfig.types', () => db.query({ text: 'SELECT 1', types: [23] })],
        ['disallowed QueryConfig.portal', () => db.query({ text: 'SELECT 1', portal: 'p' })],
        ['disallowed QueryConfig.rows', () => db.query({ text: 'SELECT 1', rows: -1 })],
        [
          'disallowed QueryConfig.query_timeout',
          () => db.query({ text: 'SELECT 1', query_timeout: 1 }),
        ],
        [
          'disallowed QueryConfig.callback',
          () => db.query({ text: 'SELECT 1', callback: () => {} }),
        ],
        ['disallowed QueryConfig.binary', () => db.query({ text: 'SELECT 1', binary: true })],
        [
          'disallowed QueryConfig.queryMode',
          () => db.query({ text: 'SELECT 1', queryMode: 'extended' }),
        ],
        [
          'invalid QueryConfig.rowMode value',
          () => db.query({ text: 'SELECT 1', rowMode: 'object' }),
        ],
        [
          'Symbol key on QueryConfig',
          () => db.query({ text: 'SELECT 1', [Symbol('x')]: 1 }),
        ],
      ];
      for (const [label, fn] of rejectedConfigProbes) {
        await assert.rejects(
          fn,
          (err) => err && err.code === 'E2E_DB_READONLY_GUARD',
          `Expected E2E_DB_READONLY_GUARD for ${label}`,
        );
      }

      // Direct assertReadOnlySql() enforces the exact same input validation
      for (const [label, call] of [
        ['direct null', () => assertReadOnlySql(null)],
        ['direct non-string text', () => assertReadOnlySql({ text: { toString: () => 'SELECT 1' } })],
        ['direct NUL byte', () => assertReadOnlySql('SELECT 1\x00')],
        ['direct 2nd-arg callback', () => assertReadOnlySql('SELECT 1', () => {})],
        ['direct 3rd-arg callback', () => assertReadOnlySql('SELECT 1', [], () => {})],
        ['direct disallowed name', () => assertReadOnlySql({ name: 'p', text: 'SELECT 1' })],
      ]) {
        assert.throws(
          call,
          (err) => err && err.code === 'E2E_DB_READONLY_GUARD',
          `Expected assertReadOnlySql to throw E2E_DB_READONLY_GUARD for ${label}`,
        );
      }

      assert.equal(await db.scalar("SELECT current_setting('transaction_read_only')"), 'on');
      assert.equal(await db.scalar("SELECT current_setting('default_transaction_read_only')"), 'on');
      assert.equal(await db.scalar("SELECT current_setting('standard_conforming_strings')"), 'on');
      assert.equal(await db.scalarNumber('SELECT COUNT(*) FROM sources'), sourcesCount);
      assert.equal(db.getLastPoolError(), null, 'Read-only pool must record zero background errors');
    } finally {
      await db.close();
      await db.close(); // idempotent
    }

    assert.equal(db.isClosed(), true);
    await assert.rejects(() => db.query('SELECT 1'), /closed/i);
  },
);

// 3. Pure Parser Edge-Case Checks (lib/http.mjs)
await check('3.1 parseHtml handles entities, reversed/single-quoted attrs, multiple & malformed JSON-LD', () => {
  const sample = `<!doctype html><html><head>
    <title>Virat &amp; Co &#8212; Cricket&#x21;</title>
    <link href='https://thelongroadcricket.com/players/virat-kohli' rel='canonical' />
    <meta content='noindex,follow' name='robots'>
    <meta content='https://thelongroadcricket.com/players/virat-kohli/og.png' property="og:image">
    <script type="application/ld+json">{"@type":"Person","name":"Virat Kohli"}</script>
    <script type="application/ld+json; charset=utf-8">{"@type":"BreadcrumbList"}</script>
    <script type="application/ld+json">{bad json</script>
  </head><body>
    <a href="/players/virat-kohli?a=1&amp;b=2">Kohli</a>
  </body></html>`;

  const parsed = parseHtml(sample);
  assert.equal(parsed.title, 'Virat & Co \u2014 Cricket!');
  assert.equal(parsed.canonical, 'https://thelongroadcricket.com/players/virat-kohli');
  assert.equal(parsed.robots, 'noindex,follow');
  assert.equal(parsed.ogImage, 'https://thelongroadcricket.com/players/virat-kohli/og.png');
  assert.equal(parsed.jsonLd.length, 2);
  assert.equal(parsed.jsonLd[0]['@type'], 'Person');
  assert.equal(parsed.jsonLd[1]['@type'], 'BreadcrumbList');
  assert.equal(parsed.jsonLdErrors.length, 1);
  assert.deepEqual(parsed.links, ['/players/virat-kohli?a=1&b=2']);
  assert.equal(decodeHtmlEntities('A &amp; B &lt;C&gt;'), 'A & B <C>');
  assert.equal(toLocalPath('https://thelongroadcricket.com/sitemap-players-1.xml?x=1'), '/sitemap-players-1.xml?x=1');
});

await check('3.2 parseXml validates valid sitemaps and rejects malformed XML edge cases', () => {
  const validIdx = `<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://thelongroadcricket.com/sitemap-players-1.xml?a=1&amp;b=2</loc></sitemap>
    </sitemapindex>`;
  const ok = parseXml(validIdx);
  assert.equal(ok.wellFormed, true, `unexpected errors: ${ok.xmlErrors.join('; ')}`);
  assert.equal(ok.rootTag, 'sitemapindex');
  assert.deepEqual(ok.locs, ['https://thelongroadcricket.com/sitemap-players-1.xml?a=1&b=2']);

  assert.equal(
    parseXml('<?xml version="1.0"?><urlset><url><loc>https://a/b?x=1&y=2</loc></url></urlset>').wellFormed,
    false,
  );
  assert.equal(
    parseXml('<?xml version="1.0"?><urlset><url></wrong></urlset>').wellFormed,
    false,
  );
  assert.equal(
    parseXml('<urlset><url><loc>https://a</loc></url></urlset>').wellFormed,
    false,
  );
  assert.equal(
    parseXml('<?xml version="1.0"?><a/><b/>').wellFormed,
    false,
  );

  const withCommentAndCdata = `<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <!-- <url><loc>https://commented.out/should-not-leak</loc></url> -->
      <url><loc>https://thelongroadcricket.com/players/virat-kohli</loc></url>
      <url><loc><![CDATA[https://thelongroadcricket.com/players?a=1&b=2]]></loc></url>
      <url><loc>https://thelongroadcricket.com/<!-- inline -->teams</loc></url>
      <note><![CDATA[<loc>https://inside-note-cdata.invalid/</loc>]]></note>
    </urlset>`;
  const parsedCC = parseXml(withCommentAndCdata);
  assert.equal(parsedCC.wellFormed, true, `unexpected errors: ${parsedCC.xmlErrors.join('; ')}`);
  assert.deepEqual(parsedCC.locs, [
    'https://thelongroadcricket.com/players/virat-kohli',
    'https://thelongroadcricket.com/players?a=1&b=2',
    'https://thelongroadcricket.com/teams',
  ]);

  const cdataLiteral = parseXml(
    '<?xml version="1.0"?><urlset><url><loc><![CDATA[https://a/b?x=1&amp;y=2]]></loc></url></urlset>',
  );
  assert.equal(cdataLiteral.wellFormed, true);
  assert.deepEqual(cdataLiteral.locs, ['https://a/b?x=1&amp;y=2']);
});

await check('3.3 parseCsv handles # comments, CRLF/LF, quoted commas/newlines, escaped quotes & errors', () => {
  const csv =
    '# Source: Cricsheet.org (CC-BY 4.0)\r\n' +
    'slug,name,note\r\n' +
    'virat-kohli,"Kohli, Virat","The ""King"""\r\n' +
    'multi-line,"Line1\nLine2",ok\n';
  const parsed = parseCsv(csv);
  assert.deepEqual(parsed.comments, ['# Source: Cricsheet.org (CC-BY 4.0)']);
  assert.deepEqual(parsed.columns, ['slug', 'name', 'note']);
  assert.equal(parsed.parseErrors.length, 0);
  assert.equal(parsed.rows.length, 2);
  assert.equal(parsed.rows[0].name, 'Kohli, Virat');
  assert.equal(parsed.rows[0].note, 'The "King"');
  assert.equal(parsed.rows[1].name, 'Line1\nLine2');

  const broken = parseCsv('a,b\n"unclosed,1');
  assert.ok(broken.parseErrors.length > 0, 'unclosed quote must produce parseError');

  const withBlankAfterComment = '# Source: Cricsheet.org (CC-BY 4.0)\r\n\r\na,b\r\n1,2\r\n';
  const parsedBlank = parseCsv(withBlankAfterComment);
  assert.deepEqual(parsedBlank.comments, ['# Source: Cricsheet.org (CC-BY 4.0)']);
  assert.deepEqual(parsedBlank.columns, ['a', 'b']);
  assert.equal(parsedBlank.parseErrors.length, 0);
  assert.equal(parsedBlank.rows.length, 1);
  assert.equal(parsedBlank.rows[0].a, '1');
  assert.equal(parsedBlank.rows[0].b, '2');
});

await check('3.4 parsePng validates 1200x630 IHDR, rejects wrong size, bad magic & truncated buffers', () => {
  const good = parsePng(makeSyntheticPng(1200, 630));
  assert.equal(good.validSignature, true);
  assert.equal(good.ihdrType, 'IHDR');
  assert.equal(good.width, 1200);
  assert.equal(good.height, 630);
  assert.equal(good.validOgDimensions, true);

  const wrongSize = parsePng(makeSyntheticPng(800, 600));
  assert.equal(wrongSize.validSignature, true);
  assert.equal(wrongSize.validOgDimensions, false);

  const badMagic = parsePng(Buffer.from('not a png at all 1234567890'));
  assert.equal(badMagic.validSignature, false);
  assert.equal(badMagic.validOgDimensions, false);

  const tiny = parsePng(Buffer.from([0x89, 0x50, 0x4e, 0x47]));
  assert.equal(tiny.validSignature, false);
});

// 4. Registry & Execution Engine Checks (lib/registry.mjs)
await check('4.1 registry validates specs, rejects duplicates, isolates errors & excludes non-matching modes', async () => {
  const reg = createRegistry();
  assert.throws(() => defineTest({ id: 'bad id', tier: 1, feature: 'F1', title: 'Valid title', modes: ['live'], run: () => {} }));
  assert.throws(() => defineTest({ id: 'T1-X-01', tier: 5, feature: 'F1', title: 'Valid title', modes: ['live'], run: () => {} }));
  assert.throws(() => defineTest({ id: 'T1-X-01', tier: 1, feature: ['F1', 'F2'], title: 'Valid title', modes: ['live'], run: () => {} }));
  assert.throws(() => defineTest({ id: 'T1-X-01', tier: 1, feature: 'F99', title: 'Valid title', modes: ['live'], run: () => {} }));
  assert.throws(() => defineTest({ id: 'T1-X-01', tier: 1, feature: 'F1', title: 'Valid title', modes: ['bogus'], run: () => {} }));
  assert.throws(() => defineTest({ id: 'T1-X-01', tier: 1, feature: 'F1', title: 'hi', modes: ['live'], run: () => {} }));
  assert.throws(() => defineTest({ id: 'T1-X-01', tier: 1, feature: 'F1', title: 'Valid title', modes: ['live'] }));

  const t3 = defineTest({ id: 'T3-X-01', tier: 3, feature: ['F1', 'F2'], title: 'Multi-feature T3', modes: ['live'], run: () => {} });
  assert.deepEqual([...t3.features], ['F1', 'F2']);

  reg.register({
    id: 'SELF-PASS-01',
    tier: 1,
    feature: 'F1',
    title: 'Always passes in live mode',
    modes: ['live'],
    run: async () => {},
  });
  reg.register({
    id: 'SELF-FAIL-02',
    tier: 1,
    feature: 'F1',
    title: 'Throws error in live mode',
    modes: ['live'],
    run: async () => {
      throw new Error('intentional self-test failure');
    },
  });
  reg.register({
    id: 'SELF-SEED-03',
    tier: 2,
    feature: 'F2',
    title: 'Seed-only test excluded in live',
    modes: ['seed'],
    run: async () => {},
  });

  assert.throws(
    () =>
      reg.register({
        id: 'SELF-PASS-01',
        tier: 1,
        feature: 'F1',
        title: 'Duplicate ID check',
        modes: ['live'],
        run: () => {},
      }),
    /Duplicate test ID/,
  );

  const { selected } = reg.select({ tier: 'all', activeModes: ['live'] });
  const report = await executeTests({
    tests: selected,
    activeModes: ['live'],
    contextByMode: { live: {} },
    totalRegistered: reg.all().length,
  });
  assert.equal(report.summary.registered, 3);
  assert.equal(report.summary.executed, 2);
  assert.equal(report.summary.passed, 1);
  assert.equal(report.summary.failed, 1);
  assert.equal(report.summary.excluded, 1);
  assert.match(report.results[1].error.message, /intentional self-test failure/);
});

await check('4.2 executeTests enforces per-test timeout (E2E_TEST_TIMEOUT) on unsettled Promise and continues', async () => {
  const reg = createRegistry();
  reg.register({
    id: 'SELF-HANG-01',
    tier: 1,
    feature: 'F1',
    title: 'Hangs forever with unsettled Promise',
    modes: ['live'],
    timeoutMs: 100,
    run: () => new Promise(() => {}),
  });
  reg.register({
    id: 'SELF-AFTER-02',
    tier: 1,
    feature: 'F1',
    title: 'Runs cleanly after prior test timed out',
    modes: ['live'],
    timeoutMs: 1000,
    run: async () => {},
  });

  const report = await executeTests({
    tests: reg.all(),
    activeModes: ['live'],
    contextByMode: { live: {} },
    totalRegistered: 2,
  });
  assert.equal(report.summary.executed, 2);
  assert.equal(report.summary.passed, 1);
  assert.equal(report.summary.failed, 1);
  assert.equal(report.results[0].id, 'SELF-HANG-01');
  assert.equal(report.results[0].status, 'fail');
  assert.equal(report.results[0].error?.code, 'E2E_TEST_TIMEOUT');
  assert.match(report.results[0].error?.message, /timed out after 100ms/);
  assert.equal(report.results[1].id, 'SELF-AFTER-02');
  assert.equal(report.results[1].status, 'pass');
});

// 5. Managed Live & Seed Server Lifecycle + Port Isolation
await check('5.1 Live SSR server startup, HTTP helpers, port lock, and zero-orphan teardown', async () => {
  const srv = await startServer({ mode: 'live', port: BASE_PORT });
  const pid = srv.pid;
  try {
    assert.equal(srv.healthz.ok, true);
    assert.equal(srv.healthz.backend, 'postgres');

    await assert.rejects(
      () => assertPortAvailable(BASE_PORT),
      (err) => err && err.code === 'E2E_PORT_IN_USE',
    );

    const home = await getHtml(srv.baseUrl, '/');
    assert.equal(home.status, 200);
    assert.ok(home.title && home.title.length > 0);
    assert.equal(home.jsonLdErrors.length, 0);

    const hz = await getJson(srv.baseUrl, '/healthz');
    assert.equal(hz.status, 200);
    assert.equal(hz.data?.ok, true);
    assert.equal(hz.data?.backend, 'postgres');

    const sm = await getXml(srv.baseUrl, '/sitemap-index.xml');
    assert.equal(sm.status, 200);
    assert.equal(sm.wellFormed, true, `sitemap XML errors: ${sm.xmlErrors.join('; ')}`);
    assert.ok(sm.locs.length >= 2);

    const csv = await getCsv(srv.baseUrl, '/exports/pathways.csv');
    assert.equal(csv.status, 200);
    assert.equal(csv.parseErrors.length, 0);
    assert.ok(csv.rows.length > 0);

    const png = await getPng(srv.baseUrl, '/players/virat-kohli/og.png');
    assert.equal(png.status, 200);
    assert.equal(png.validOgDimensions, true);

    const robots = await getText(srv.baseUrl, '/robots.txt');
    assert.equal(robots.status, 200);
    assert.match(robots.text, /sitemap-index\.xml/i);
  } finally {
    await srv.stop();
  }

  await assertPortAvailable(BASE_PORT);
  assertProcessGone(pid);
});

await check('5.2 Seed SSR server strips DATABASE_URL explicitly, serves stub noindex & cleans up PID', async () => {
  const prevDbUrl = process.env.DATABASE_URL;
  process.env.DATABASE_URL = DEFAULT_DATABASE_URL;
  let srv = null;
  let pid = null;
  try {
    srv = await startServer({ mode: 'seed', port: BASE_PORT + 1 });
    pid = srv.pid;
    assert.equal(srv.healthz.ok, true);
    assert.ok(
      srv.healthz.backend === 'seed' || srv.healthz.backend === 'pilot-seed',
      `expected seed/pilot-seed backend, got ${srv.healthz.backend}`,
    );

    const stub = await getHtml(srv.baseUrl, '/players/unverified-stub-cricketer');
    assert.equal(stub.status, 200);
    assert.ok(
      stub.robots && stub.robots.toLowerCase().includes('noindex'),
      `expected noindex on stub, got robots=${stub.robots}`,
    );
  } finally {
    if (prevDbUrl === undefined) delete process.env.DATABASE_URL;
    else process.env.DATABASE_URL = prevDbUrl;
    if (srv) await srv.stop();
  }

  await assertPortAvailable(BASE_PORT + 1);
  assertProcessGone(pid);
});

await check('5.3 standalone startServer() exits 130 on SIGINT with zero orphan SSR child', async () => {
  const serverModUrl = pathToFileURL(path.join(E2E_DIR, 'lib/server.mjs')).href;
  const probeScript =
    `import { startServer } from ${JSON.stringify(serverModUrl)};\n` +
    `const srv = await startServer({ mode: 'seed', port: ${BASE_PORT + 1} });\n` +
    `process.stdout.write('READY:' + srv.pid + '\\n');\n`;

  const wrapper = spawn(process.execPath, ['--input-type=module', '-e', probeScript], {
    cwd: E2E_DIR,
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  let stdout = '';
  let stderr = '';
  let childPid = null;
  wrapper.stdout.setEncoding('utf8');
  wrapper.stderr.setEncoding('utf8');

  const readyPromise = new Promise((resolve, reject) => {
    const timer = setTimeout(
      () => reject(new Error(`Standalone startServer probe timed out (stderr=${stderr})`)),
      15_000,
    );
    wrapper.stdout.on('data', (chunk) => {
      stdout += chunk;
      const m = /READY:(\d+)/.exec(stdout);
      if (m) {
        clearTimeout(timer);
        resolve(Number(m[1]));
      }
    });
    wrapper.stderr.on('data', (chunk) => {
      stderr += chunk;
    });
    wrapper.once('exit', (code, signal) => {
      clearTimeout(timer);
      reject(new Error(`Probe exited before READY (code=${code}, signal=${signal}, stderr=${stderr})`));
    });
  });

  const exitPromise = new Promise((resolve) => {
    wrapper.once('exit', (code, signal) => resolve({ code, signal }));
  });

  try {
    childPid = await readyPromise;
    wrapper.kill('SIGINT');
    const { code, signal } = await exitPromise;
    assert.equal(
      code,
      130,
      `Expected standalone startServer() SIGINT exit code 130, got code=${code} signal=${signal} stderr=${stderr}`,
    );
  } finally {
    if (wrapper.exitCode === null && wrapper.signalCode === null) {
      try {
        wrapper.kill('SIGKILL');
      } catch {
        // Ignore
      }
    }
  }

  assert.ok(Number.isInteger(childPid) && childPid > 0);
  await assertPortAvailable(BASE_PORT + 1);
  assertProcessGone(childPid);
});

// 6. Non-Mutating CLI Runner Checks
await check('6.1 runAuditScript (read-only PGOPTIONS) and runScraperTests succeed', async () => {
  const audit = await runAuditScript();
  assert.equal(
    audit.exitCode,
    0,
    `audit-data-capture.py failed (exit=${audit.exitCode}): ${audit.stderr}`,
  );
  assert.match(
    audit.stdout,
    /ALL DATA INTEGRITY ASSERTIONS PASSED/,
    'expected ALL DATA INTEGRITY ASSERTIONS PASSED in audit stdout',
  );

  const scrapers = await runScraperTests();
  assert.equal(
    scrapers.exitCode,
    0,
    `npm run test:scrapers failed (exit=${scrapers.exitCode}): ${scrapers.stderr}`,
  );
});

// 7. Full 4-Tier Coverage Inventory Gate (TEST_INFRA.md § 5)
await check(
  '7.1 4-tier E2E suite inventory meets TEST_INFRA coverage thresholds & zero duplicate IDs',
  async () => {
    const runnerPath = path.join(E2E_DIR, 'run-e2e.mjs');
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'e2e-list-inventory-'));
    const jsonPath = path.join(tmpDir, 'inventory.json');
    try {
      const res = await runCommand(process.execPath, [
        runnerPath,
        '--list',
        '--json',
        jsonPath,
      ]);
      assert.equal(
        res.exitCode,
        0,
        `expected --list --json exit 0, got ${res.exitCode} (stderr=${res.stderr})`,
      );
      assert.match(res.stdout, /Tier 1:/);
      assert.match(res.stdout, /Tier 2:/);
      assert.match(res.stdout, /Tier 3:/);
      assert.match(res.stdout, /Tier 4:/);

      assert.ok(fs.existsSync(jsonPath), `expected JSON inventory file at ${jsonPath}`);
      const payload = JSON.parse(fs.readFileSync(jsonPath, 'utf8'));

      assert.deepEqual(
        payload.config?.loadedTiers,
        [1, 2, 3, 4],
        `expected loadedTiers [1,2,3,4], got ${JSON.stringify(payload.config?.loadedTiers)}`,
      );

      const inv = payload.inventory;
      assert.ok(inv && typeof inv === 'object', 'missing inventory payload');
      const t1 = Number(inv.byTier?.['1'] ?? 0);
      const t2 = Number(inv.byTier?.['2'] ?? 0);
      const t3 = Number(inv.byTier?.['3'] ?? 0);
      const t4 = Number(inv.byTier?.['4'] ?? 0);
      const total = Number(inv.total ?? 0);

      assert.ok(t1 >= 50, `Tier 1 count must be >= 50, got ${t1}`);
      assert.ok(t2 >= 50, `Tier 2 count must be >= 50, got ${t2}`);
      assert.ok(t3 >= 15, `Tier 3 count must be >= 15, got ${t3}`);
      assert.ok(t4 >= 8, `Tier 4 count must be >= 8, got ${t4}`);
      assert.ok(total >= 123, `Total test count must be >= 123, got ${total}`);
      assert.equal(total, t1 + t2 + t3 + t4, 'inventory.total must equal sum of Tiers 1..4');

      const features = ['F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9', 'F10'];
      for (const tierKey of ['1', '2']) {
        const byFeat = inv.byTierFeature?.[tierKey] || {};
        for (const f of features) {
          const count = Number(byFeat[f] ?? 0);
          assert.ok(
            count >= 5,
            `Tier ${tierKey} feature ${f} count must be >= 5, got ${count}`,
          );
        }
      }

      assert.ok(Array.isArray(payload.tests), 'payload.tests must be an array');
      assert.equal(payload.tests.length, total, 'payload.tests.length must equal inventory.total');
      const seenIds = new Set();
      for (const t of payload.tests) {
        assert.ok(typeof t.id === 'string' && t.id.length > 0, `invalid test id: ${t.id}`);
        assert.ok(!seenIds.has(t.id), `duplicate test ID detected: ${t.id}`);
        seenIds.add(t.id);
      }
      assert.equal(seenIds.size, total, 'unique ID count must equal total');
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  },
);

console.log(`\nSelf-Test Result: ${passed} passed, ${failed} failed.`);
process.exit(failed === 0 ? 0 : 1);
