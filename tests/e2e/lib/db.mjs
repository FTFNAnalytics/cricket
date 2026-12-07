import assert from 'node:assert/strict';
import pg from 'pg';

const { Pool } = pg;

export const DEFAULT_DATABASE_URL =
  'postgresql://longroad:longroad_dev@127.0.0.1:5432/longroad_cricket';

/**
 * Redact password credentials from a PostgreSQL connection URI for safe logging.
 * @param {string} uri
 * @returns {string}
 */
export function redactDatabaseUrl(uri) {
  if (typeof uri !== 'string' || !uri.trim()) {
    return '<invalid-db-url>';
  }
  try {
    const parsed = new URL(uri);
    if (parsed.password) {
      parsed.password = '***';
    }
    return parsed.toString();
  } catch {
    return '<invalid-db-url>';
  }
}

const SENSITIVE_QUOTED_IDENTIFIERS = new Set([
  'transaction_read_only',
  'default_transaction_read_only',
  'standard_conforming_strings',
  'set_config',
  'pg_settings',
  'query_to_xml',
  'query_to_xmlschema',
  'query_to_xml_and_xmlschema',
  'ts_stat',
  'ts_rewrite',
]);

const READONLY_OVERRIDE_PATTERNS = [
  /\bSET\s+(?:(?:LOCAL|SESSION)\s+)?TRANSACTION\b/i,
  /\bSET\s+(?:(?:LOCAL|SESSION)\s+)?(?:"(?:(?:default_)?transaction_read_only|standard_conforming_strings)"|(?:(?:default_)?transaction_read_only|standard_conforming_strings)\b)/i,
  /\bSET\s+(?:(?:LOCAL|SESSION)\s+)?SESSION\s+CHARACTERISTICS\b/i,
  /\bRESET\s+(?:"(?:(?:default_)?transaction_read_only|standard_conforming_strings)"|(?:(?:default_)?transaction_read_only|standard_conforming_strings|ALL)\b)/i,
  /\bDISCARD\s+ALL\b/i,
  /\b(?:BEGIN|START\s+TRANSACTION)\b[^;]*\bREAD\s+WRITE\b/i,
  /(?:"set_config"|\bset_config\b)\s*\(/i,
  /(?:^|;)\s*DO\b/i,
  /\bUPDATE\s+(?:ONLY(?:\s*\(\s*|\s+))?(?:(?:[A-Za-z_\u0080-\uffff][A-Za-z0-9_$\u0080-\uffff]*|"[a-z_]+")\s*\.\s*){0,2}(?:"pg_settings"|\bpg_settings\b)/i,
  /(?:"(?:query_to_xml(?:schema|_and_xmlschema)?|ts_stat|ts_rewrite)"|\b(?:query_to_xml(?:schema|_and_xmlschema)?|ts_stat|ts_rewrite)\b)\s*\(/i,
  /"__e2e_invalid_uescape__"/,
];

function isIdentStartCode(code) {
  return (
    (code >= 65 && code <= 90) || // A-Z
    (code >= 97 && code <= 122) || // a-z
    code === 95 || // _
    code >= 128
  );
}

function isIdentContCode(code) {
  return (
    isIdentStartCode(code) ||
    (code >= 48 && code <= 57) || // 0-9
    code === 36 // $
  );
}

function isDolqContCode(code) {
  return isIdentStartCode(code) || (code >= 48 && code <= 57); // 0-9 (excludes $)
}

function isHexCharCode(code) {
  return (
    (code >= 48 && code <= 57) ||
    (code >= 65 && code <= 70) ||
    (code >= 97 && code <= 102)
  );
}

function isWhitespaceCode(code) {
  return code === 32 || code === 9 || code === 10 || code === 11 || code === 12 || code === 13;
}

function skipWsAndComments(sql, pos) {
  const len = sql.length;
  let i = pos;
  while (i < len) {
    const code = sql.charCodeAt(i);
    if (isWhitespaceCode(code)) {
      i += 1;
      continue;
    }
    if (code === 45 && i + 1 < len && sql.charCodeAt(i + 1) === 45) {
      i += 2;
      while (i < len && sql.charCodeAt(i) !== 10 && sql.charCodeAt(i) !== 13) i += 1;
      continue;
    }
    if (code === 47 && i + 1 < len && sql.charCodeAt(i + 1) === 42) {
      i += 2;
      let depth = 1;
      while (i < len && depth > 0) {
        if (sql.charCodeAt(i) === 47 && i + 1 < len && sql.charCodeAt(i + 1) === 42) {
          depth += 1;
          i += 2;
        } else if (sql.charCodeAt(i) === 42 && i + 1 < len && sql.charCodeAt(i + 1) === 47) {
          depth -= 1;
          i += 2;
        } else {
          i += 1;
        }
      }
      continue;
    }
    break;
  }
  return i;
}

function decodeUnicodeIdent(raw, escChar) {
  if (!raw.includes(escChar)) return raw;
  let out = '';
  let k = 0;
  const n = raw.length;
  while (k < n) {
    if (raw[k] === escChar) {
      if (k + 1 < n && raw[k + 1] === escChar) {
        out += escChar;
        k += 2;
        continue;
      }
      if (k + 7 < n && raw[k + 1] === '+') {
        let valid = true;
        for (let h = 2; h < 8; h += 1) {
          if (!isHexCharCode(raw.charCodeAt(k + h))) {
            valid = false;
            break;
          }
        }
        if (valid) {
          const cp = parseInt(raw.slice(k + 2, k + 8), 16);
          if (cp <= 0x10ffff) {
            out += String.fromCodePoint(cp);
            k += 8;
            continue;
          }
        }
      }
      if (k + 4 < n) {
        let valid = true;
        for (let h = 1; h < 5; h += 1) {
          if (!isHexCharCode(raw.charCodeAt(k + h))) {
            valid = false;
            break;
          }
        }
        if (valid) {
          const cp = parseInt(raw.slice(k + 1, k + 5), 16);
          out += String.fromCharCode(cp);
          k += 5;
          continue;
        }
      }
    }
    out += raw[k];
    k += 1;
  }
  return out;
}

function findQuoteContinue(sql, pos) {
  const len = sql.length;
  let i = pos;
  let sawNewline = false;
  while (i < len) {
    const code = sql.charCodeAt(i);
    if (code === 10 || code === 13) {
      sawNewline = true;
      i += 1;
      continue;
    }
    if (code === 32 || code === 9 || code === 11 || code === 12) {
      i += 1;
      continue;
    }
    if (code === 45 && i + 1 < len && sql.charCodeAt(i + 1) === 45) {
      i += 2;
      while (i < len && sql.charCodeAt(i) !== 10 && sql.charCodeAt(i) !== 13) {
        i += 1;
      }
      continue;
    }
    break;
  }
  return sawNewline && i < len && sql.charCodeAt(i) === 39 ? i : -1;
}

function scanStandardSingleQuoted(sql, openQuoteIdx) {
  const len = sql.length;
  let i = openQuoteIdx + 1;
  while (i < len) {
    if (sql.charCodeAt(i) === 39) {
      if (i + 1 < len && sql.charCodeAt(i + 1) === 39) {
        i += 2;
      } else {
        return i + 1;
      }
    } else {
      i += 1;
    }
  }
  return len;
}

function scanEscapeSingleQuoted(sql, openQuoteIdx) {
  const len = sql.length;
  let i = openQuoteIdx;
  while (true) {
    i += 1; // skip opening '
    let closed = false;
    while (i < len) {
      const code = sql.charCodeAt(i);
      if (code === 92) {
        i = i + 1 < len ? i + 2 : len;
      } else if (code === 39) {
        if (i + 1 < len && sql.charCodeAt(i + 1) === 39) {
          i += 2;
        } else {
          i += 1;
          closed = true;
          break;
        }
      } else {
        i += 1;
      }
    }
    if (!closed) return len;
    const cont = findQuoteContinue(sql, i);
    if (cont === -1) return i;
    i = cont;
  }
}

function parseStandardSingleQuotedValue(sql, openQuoteIdx) {
  const len = sql.length;
  let i = openQuoteIdx;
  let value = '';
  while (true) {
    i += 1; // skip opening '
    let segStart = i;
    let closed = false;
    while (i < len) {
      if (sql.charCodeAt(i) === 39) {
        if (i + 1 < len && sql.charCodeAt(i + 1) === 39) {
          value += sql.slice(segStart, i + 1);
          i += 2;
          segStart = i;
        } else {
          value += sql.slice(segStart, i);
          i += 1;
          closed = true;
          break;
        }
      } else {
        i += 1;
      }
    }
    if (!closed) return null;
    const cont = findQuoteContinue(sql, i);
    if (cont === -1) return { value, nextIdx: i };
    i = cont;
  }
}

function parseDollarQuotedValue(sql, startIdx) {
  const len = sql.length;
  let j = startIdx + 1;
  if (j < len && sql.charCodeAt(j) === 36) {
    const closeIdx = sql.indexOf('$$', j + 1);
    if (closeIdx === -1) return null;
    return { value: sql.slice(j + 1, closeIdx), nextIdx: closeIdx + 2 };
  }
  if (j < len && isIdentStartCode(sql.charCodeAt(j))) {
    j += 1;
    while (j < len && isDolqContCode(sql.charCodeAt(j))) j += 1;
    if (j < len && sql.charCodeAt(j) === 36) {
      const delim = sql.slice(startIdx, j + 1);
      const closeIdx = sql.indexOf(delim, j + 1);
      if (closeIdx === -1) return null;
      return { value: sql.slice(j + 1, closeIdx), nextIdx: closeIdx + delim.length };
    }
  }
  return null;
}

function parseEscapeSingleQuotedValue(sql, openQuoteIdx) {
  const len = sql.length;
  let i = openQuoteIdx;
  let value = '';
  while (true) {
    i += 1; // skip opening '
    let closed = false;
    while (i < len) {
      const code = sql.charCodeAt(i);
      if (code === 92) {
        if (i + 1 >= len) return null;
        const next = sql.charCodeAt(i + 1);
        if (next === 98) {
          value += '\b';
          i += 2;
        } else if (next === 102) {
          value += '\f';
          i += 2;
        } else if (next === 110) {
          value += '\n';
          i += 2;
        } else if (next === 114) {
          value += '\r';
          i += 2;
        } else if (next === 116) {
          value += '\t';
          i += 2;
        } else if (next === 120) {
          let hEnd = i + 2;
          while (hEnd < len && hEnd < i + 4 && isHexCharCode(sql.charCodeAt(hEnd))) {
            hEnd += 1;
          }
          if (hEnd === i + 2) return null;
          const cp = parseInt(sql.slice(i + 2, hEnd), 16);
          if (cp === 0) return null;
          value += String.fromCharCode(cp);
          i = hEnd;
        } else if (next === 117) {
          if (i + 6 > len) return null;
          for (let k = i + 2; k < i + 6; k += 1) {
            if (!isHexCharCode(sql.charCodeAt(k))) return null;
          }
          const cp = parseInt(sql.slice(i + 2, i + 6), 16);
          if (cp === 0) return null;
          value += String.fromCharCode(cp);
          i += 6;
        } else if (next === 85) {
          if (i + 10 > len) return null;
          for (let k = i + 2; k < i + 10; k += 1) {
            if (!isHexCharCode(sql.charCodeAt(k))) return null;
          }
          const cp = parseInt(sql.slice(i + 2, i + 10), 16);
          if (cp === 0 || cp > 0x10ffff) return null;
          value += String.fromCodePoint(cp);
          i += 10;
        } else if (next >= 48 && next <= 55) {
          let oEnd = i + 2;
          while (oEnd < len && oEnd < i + 4) {
            const oc = sql.charCodeAt(oEnd);
            if (oc >= 48 && oc <= 55) oEnd += 1;
            else break;
          }
          const cp = parseInt(sql.slice(i + 1, oEnd), 8);
          if (cp === 0 || cp > 0xff) return null;
          value += String.fromCharCode(cp);
          i = oEnd;
        } else {
          value += sql[i + 1];
          i += 2;
        }
      } else if (code === 39) {
        if (i + 1 < len && sql.charCodeAt(i + 1) === 39) {
          value += "'";
          i += 2;
        } else {
          i += 1;
          closed = true;
          break;
        }
      } else {
        value += sql[i];
        i += 1;
      }
    }
    if (!closed) return null;
    const cont = findQuoteContinue(sql, i);
    if (cont === -1) return { value, nextIdx: i };
    i = cont;
  }
}

function parseUescapeSconst(sql, pos) {
  const len = sql.length;
  if (pos >= len) return null;
  const code = sql.charCodeAt(pos);
  if (code === 39) {
    return parseStandardSingleQuotedValue(sql, pos);
  }
  if (code === 36) {
    return parseDollarQuotedValue(sql, pos);
  }
  if ((code === 69 || code === 101) && pos + 1 < len && sql.charCodeAt(pos + 1) === 39) {
    return parseEscapeSingleQuotedValue(sql, pos + 1);
  }
  return null;
}

function scanDoubleQuoted(sql, openQuoteIdx) {
  const len = sql.length;
  let i = openQuoteIdx + 1;
  let raw = '';
  let segStart = i;
  while (i < len) {
    if (sql.charCodeAt(i) === 34) {
      if (i + 1 < len && sql.charCodeAt(i + 1) === 34) {
        raw += sql.slice(segStart, i + 1);
        i += 2;
        segStart = i;
      } else {
        raw += sql.slice(segStart, i);
        return { raw, nextIdx: i + 1 };
      }
    } else {
      i += 1;
    }
  }
  raw += sql.slice(segStart, len);
  return { raw, nextIdx: len };
}

/**
 * Single-pass O(N) PostgreSQL lexical sanitizer for the read-only SQL guard.
 * - Strips `--` (CR/LF terminated) and nested block comments to `' '`
 * - Replaces all string literal interiors (`'...'`, `E'...'` incl. `quotecontinue`, `B'...'`, `X'...'`, `N'...'`, `U&'...'`, `$tag$...$tag$`, `$$...$$`) with space-padded `''`
 * - Preserves positional parameters (`$1`, `$2`, ...) and unquoted identifiers/keywords
 * - Normalizes double-quoted (`"..."`) and Unicode double-quoted (`U&"..." [UESCAPE <SCONST>]`) identifiers to space-padded `"<name>"` for sensitive GUC/function identifiers and `"_id_"` for all others (failing closed on undecodable `UESCAPE`)
 *
 * @param {string} sql
 * @returns {string}
 */
export function sanitizeSqlForGuard(sql) {
  if (typeof sql !== 'string' || !sql) return '';
  const len = sql.length;
  const parts = [];
  let i = 0;

  while (i < len) {
    const code = sql.charCodeAt(i);

    // 1. Line comment: -- ... (\n | \r | EOF)
    if (code === 45 && i + 1 < len && sql.charCodeAt(i + 1) === 45) {
      parts.push(' ');
      i += 2;
      while (i < len && sql.charCodeAt(i) !== 10 && sql.charCodeAt(i) !== 13) i += 1;
      continue;
    }

    // 2. Nested block comment: /* ... /* ... */ ... */
    if (code === 47 && i + 1 < len && sql.charCodeAt(i + 1) === 42) {
      parts.push(' ');
      i += 2;
      let depth = 1;
      while (i < len && depth > 0) {
        if (sql.charCodeAt(i) === 47 && i + 1 < len && sql.charCodeAt(i + 1) === 42) {
          depth += 1;
          i += 2;
        } else if (sql.charCodeAt(i) === 42 && i + 1 < len && sql.charCodeAt(i + 1) === 47) {
          depth -= 1;
          i += 2;
        } else {
          i += 1;
        }
      }
      continue;
    }

    // 3. Standard single-quoted string literal: '...'
    if (code === 39) {
      i = scanStandardSingleQuoted(sql, i);
      parts.push(" '' ");
      continue;
    }

    // 4. Double-quoted identifier: "..."
    if (code === 34) {
      const { raw, nextIdx } = scanDoubleQuoted(sql, i);
      i = nextIdx;
      const lower = raw.toLowerCase();
      parts.push(SENSITIVE_QUOTED_IDENTIFIERS.has(lower) ? ` "${lower}" ` : ' "_id_" ');
      continue;
    }

    // 5. Dollar-quoted string literal: $$...$$ or $tag$...$tag$
    if (code === 36) {
      let j = i + 1;
      if (j < len && sql.charCodeAt(j) === 36) {
        const closeIdx = sql.indexOf('$$', j + 1);
        i = closeIdx === -1 ? len : closeIdx + 2;
        parts.push(" '' ");
        continue;
      }
      if (j < len && isIdentStartCode(sql.charCodeAt(j))) {
        j += 1;
        while (j < len && isDolqContCode(sql.charCodeAt(j))) j += 1;
        if (j < len && sql.charCodeAt(j) === 36) {
          const delim = sql.slice(i, j + 1);
          const closeIdx = sql.indexOf(delim, j + 1);
          i = closeIdx === -1 ? len : closeIdx + delim.length;
          parts.push(" '' ");
          continue;
        }
      }
      parts.push('$');
      i += 1;
      continue;
    }

    // 6. Identifier or prefixed string/unicode-identifier literal
    if (isIdentStartCode(code)) {
      const lowerCh = code >= 65 && code <= 90 ? code + 32 : code;

      // 6a. Escape string: E'...' / e'...' (including PG 16 multiline quotecontinue)
      if (lowerCh === 101 && i + 1 < len && sql.charCodeAt(i + 1) === 39) {
        i = scanEscapeSingleQuoted(sql, i + 1);
        parts.push(" '' ");
        continue;
      }

      // 6b. Bit/hex/national string: B'...', X'...', N'...'
      if (
        (lowerCh === 98 || lowerCh === 120 || lowerCh === 110) &&
        i + 1 < len &&
        sql.charCodeAt(i + 1) === 39
      ) {
        i = scanStandardSingleQuoted(sql, i + 1);
        parts.push(" '' ");
        continue;
      }

      // 6c. Unicode string (U&'...') or Unicode quoted identifier (U&"..." [UESCAPE <SCONST>])
      if (lowerCh === 117 && i + 2 < len && sql.charCodeAt(i + 1) === 38) {
        const qCode = sql.charCodeAt(i + 2);
        if (qCode === 39) {
          i = scanStandardSingleQuoted(sql, i + 2);
          parts.push(" '' ");
          continue;
        }
        if (qCode === 34) {
          const { raw, nextIdx } = scanDoubleQuoted(sql, i + 2);
          i = nextIdx;
          let escChar = '\\';
          let invalidUescape = false;
          const probe = skipWsAndComments(sql, i);
          if (
            probe + 7 <= len &&
            sql.slice(probe, probe + 7).toLowerCase() === 'uescape' &&
            (probe + 7 === len || !isIdentContCode(sql.charCodeAt(probe + 7)))
          ) {
            const escPos = skipWsAndComments(sql, probe + 7);
            const parsedEsc = parseUescapeSconst(sql, escPos);
            if (parsedEsc && parsedEsc.value.length === 1) {
              escChar = parsedEsc.value;
              i = parsedEsc.nextIdx;
            } else {
              invalidUescape = true;
              i = probe + 7;
            }
          }
          if (invalidUescape) {
            parts.push(' "__e2e_invalid_uescape__" ');
          } else {
            const decoded = decodeUnicodeIdent(raw, escChar).toLowerCase();
            parts.push(
              SENSITIVE_QUOTED_IDENTIFIERS.has(decoded) ? ` "${decoded}" ` : ' "_id_" ',
            );
          }
          continue;
        }
      }

      // 6d. Atomic unquoted identifier/keyword
      const start = i;
      i += 1;
      while (i < len && isIdentContCode(sql.charCodeAt(i))) i += 1;
      parts.push(sql.slice(start, i));
      continue;
    }

    // 7. Batch non-special characters (digits, operators, whitespace, punctuation)
    const start = i;
    i += 1;
    while (i < len) {
      const c = sql.charCodeAt(i);
      if (c === 45 || c === 47 || c === 39 || c === 34 || c === 36 || isIdentStartCode(c)) {
        break;
      }
      i += 1;
    }
    parts.push(sql.slice(start, i));
  }

  return parts.join('');
}

const ALLOWED_QUERY_CONFIG_KEYS = new Set(['text', 'values', 'rowMode']);
const MAX_PG_BIND_PARAMS = 65_535;

function createReadOnlyGuardError(message) {
  return Object.assign(new Error(message), { code: 'E2E_DB_READONLY_GUARD' });
}

function cloneArraySnapshot(rawValues) {
  if (!Array.isArray(rawValues)) {
    throw createReadOnlyGuardError(
      'Read-only DB guard requires query params/values to be an array',
    );
  }
  const len = rawValues.length;
  if (!Number.isInteger(len) || len < 0 || len > MAX_PG_BIND_PARAMS) {
    throw createReadOnlyGuardError(
      `Read-only DB guard rejected query params length ${String(len)}`,
    );
  }
  const out = new Array(len);
  for (let i = 0; i < len; i += 1) {
    out[i] = rawValues[i];
  }
  return out;
}

/**
 * Validate and normalize `(sql, params, extra)` into a fresh, hermetic descriptor
 * so no caller object, Proxy, prototype chain, callback, or disallowed pg QueryConfig
 * property can ever reach PostgreSQL or `pg`.
 *
 * @param {string | { text: string, values?: unknown[], rowMode?: 'array' }} sql
 * @param {unknown[]} [params]
 * @param {unknown[]} [extra]
 * @returns {{ text: string, values: unknown[] | undefined, rowMode: 'array' | undefined }}
 */
export function normalizeQueryInput(sql, params, extra = []) {
  if (Array.isArray(extra) ? extra.some((arg) => arg !== undefined) : extra !== undefined) {
    throw createReadOnlyGuardError(
      'Read-only DB guard does not accept callback or extra query arguments',
    );
  }
  if (params !== undefined && !Array.isArray(params)) {
    throw createReadOnlyGuardError(
      'Read-only DB guard rejected non-array query params',
    );
  }

  if (typeof sql === 'string') {
    if (sql.includes('\0')) {
      throw createReadOnlyGuardError(
        'Read-only DB guard rejected NUL byte in SQL string',
      );
    }
    const safeParams = params === undefined ? undefined : cloneArraySnapshot(params);
    return { text: sql, values: safeParams, rowMode: undefined };
  }

  if (sql && typeof sql === 'object' && !Array.isArray(sql)) {
    const proto = Object.getPrototypeOf(sql);
    if (proto !== Object.prototype && proto !== null) {
      throw createReadOnlyGuardError(
        'Read-only DB guard rejected non-plain query config object',
      );
    }

    if ('submit' in sql) {
      throw createReadOnlyGuardError(
        'Read-only DB guard rejected custom Submittable query object',
      );
    }

    if (Object.prototype.hasOwnProperty.call(sql, '__proto__')) {
      throw createReadOnlyGuardError(
        'Read-only DB guard rejected QueryConfig with own __proto__ property',
      );
    }

    for (const key of Reflect.ownKeys(sql)) {
      if (typeof key !== 'string' || !ALLOWED_QUERY_CONFIG_KEYS.has(key)) {
        throw createReadOnlyGuardError(
          `Read-only DB guard rejected disallowed QueryConfig property: ${String(key)}`,
        );
      }
    }

    const text = sql.text;
    if (typeof text !== 'string') {
      throw createReadOnlyGuardError(
        'Read-only DB guard requires QueryConfig.text to be a string',
      );
    }
    if (text.includes('\0')) {
      throw createReadOnlyGuardError(
        'Read-only DB guard rejected NUL byte in QueryConfig.text',
      );
    }

    const rawValues = Object.prototype.hasOwnProperty.call(sql, 'values')
      ? sql.values
      : undefined;
    if (rawValues !== undefined && params !== undefined) {
      throw createReadOnlyGuardError(
        'Read-only DB guard rejected ambiguous query with both QueryConfig.values and params',
      );
    }
    const effectiveValues = rawValues !== undefined ? rawValues : params;
    const safeValues =
      effectiveValues === undefined ? undefined : cloneArraySnapshot(effectiveValues);

    const rowMode = Object.prototype.hasOwnProperty.call(sql, 'rowMode')
      ? sql.rowMode
      : undefined;
    if (rowMode !== undefined && rowMode !== 'array') {
      throw createReadOnlyGuardError(
        'Read-only DB guard requires QueryConfig.rowMode to be "array" when specified',
      );
    }

    return { text, values: safeValues, rowMode };
  }

  throw createReadOnlyGuardError(
    'Read-only DB guard requires a SQL string or plain QueryConfig object',
  );
}

/**
 * Reject invalid query inputs or SQL attempting to override session/transaction read-only mode
 * before it reaches PostgreSQL.
 * Leaves DML/DDL probes (INSERT, CREATE TEMP TABLE, etc.) untouched so PostgreSQL enforces SQLSTATE 25006.
 *
 * @param {string | { text: string, values?: unknown[], rowMode?: 'array' }} sql
 * @param {unknown[]} [params]
 * @param {...unknown} extra
 */
export function assertReadOnlySql(sql, params, ...extra) {
  const { text } = normalizeQueryInput(sql, params, extra);
  if (!text) return;

  const sanitized = sanitizeSqlForGuard(text);
  for (const pattern of READONLY_OVERRIDE_PATTERNS) {
    if (pattern.test(sanitized)) {
      throw createReadOnlyGuardError(
        'Read-only DB guard rejected SQL attempting to override transaction read-only mode',
      );
    }
  }
}

/**
 * Create a strictly read-only PostgreSQL pool handle.
 * Enforces `default_transaction_read_only=on` at connection startup and
 * verifies `current_setting('transaction_read_only') === 'on'`.
 *
 * @param {string} [databaseUrl]
 * @param {object} [options]
 */
export async function createReadOnlyDb(
  databaseUrl = process.env.DATABASE_URL || DEFAULT_DATABASE_URL,
  options = {},
) {
  if (!databaseUrl || typeof databaseUrl !== 'string' || !databaseUrl.trim()) {
    throw Object.assign(new Error('Read-only DB requires a non-empty databaseUrl'), {
      code: 'E2E_DB_CONFIG',
    });
  }

  const pool = new Pool({
    connectionString: databaseUrl,
    options: '-c default_transaction_read_only=on -c standard_conforming_strings=on',
    max: options.max ?? 4,
    connectionTimeoutMillis: options.connectionTimeoutMillis ?? 10_000,
    idleTimeoutMillis: options.idleTimeoutMillis ?? 15_000,
    statement_timeout: options.statementTimeoutMs ?? 30_000,
    application_name: 'longroad_e2e_readonly',
  });

  let lastPoolError = null;
  pool.on('error', (err) => {
    lastPoolError = err;
  });

  let databaseName;
  try {
    const res = await pool.query(`
      SELECT
        current_database() AS db,
        current_setting('transaction_read_only') AS ro,
        current_setting('default_transaction_read_only') AS default_ro,
        current_setting('standard_conforming_strings') AS scs
    `);
    const row = res.rows[0];
    if (!row || row.ro !== 'on' || row.default_ro !== 'on' || row.scs !== 'on') {
      await pool.end().catch(() => {});
      throw Object.assign(
        new Error(
          `Read-only transaction guard failed on ${redactDatabaseUrl(databaseUrl)}: ` +
            `transaction_read_only=${row?.ro}, default_transaction_read_only=${row?.default_ro}, ` +
            `standard_conforming_strings=${row?.scs}`,
        ),
        { code: 'E2E_DB_NOT_READONLY' },
      );
    }
    databaseName = row.db;
  } catch (err) {
    if (err?.code === 'E2E_DB_NOT_READONLY') {
      throw err;
    }
    await pool.end().catch(() => {});
    throw Object.assign(
      new Error(
        `Failed to connect read-only DB at ${redactDatabaseUrl(databaseUrl)}: ${err.message}`,
      ),
      { code: 'E2E_DB_CONNECT', cause: err },
    );
  }

  let closed = false;

  async function query(sql, params, ...extra) {
    if (closed) {
      throw new Error('Read-only DB pool is closed');
    }
    const normalized = normalizeQueryInput(sql, params, extra);
    assertReadOnlySql(normalized.text);
    if (normalized.rowMode === 'array') {
      const cfg =
        normalized.values !== undefined
          ? { text: normalized.text, values: normalized.values, rowMode: 'array' }
          : { text: normalized.text, rowMode: 'array' };
      return pool.query(cfg);
    }
    return normalized.values !== undefined
      ? pool.query(normalized.text, normalized.values)
      : pool.query(normalized.text);
  }

  async function rows(sql, params, ...extra) {
    const res = await query(sql, params, ...extra);
    return res.rows;
  }

  async function one(sql, params, ...extra) {
    const list = await rows(sql, params, ...extra);
    return list[0] ?? null;
  }

  async function scalar(sql, params, ...extra) {
    const row = await one(sql, params, ...extra);
    if (!row) return null;
    const vals = Object.values(row);
    return vals.length > 0 ? vals[0] : null;
  }

  async function scalarNumber(sql, params, ...extra) {
    const val = await scalar(sql, params, ...extra);
    if (val === null || val === undefined) return null;
    const num = Number(val);
    assert.ok(
      Number.isFinite(num),
      `scalarNumber expected finite number, got ${JSON.stringify(val)}`,
    );
    return num;
  }

  async function close() {
    if (closed) return;
    closed = true;
    await pool.end();
  }

  return {
    databaseName,
    readOnly: true,
    isClosed: () => closed,
    getLastPoolError: () => lastPoolError,
    query,
    rows,
    one,
    scalar,
    scalarNumber,
    close,
  };
}
