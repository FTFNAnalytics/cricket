const NAMED_ENTITIES = {
  amp: '&',
  lt: '<',
  gt: '>',
  quot: '"',
  apos: "'",
  nbsp: '\u00A0',
};

/**
 * Decode common HTML & XML character entities safely.
 * @param {string} str
 * @returns {string}
 */
export function decodeHtmlEntities(str) {
  if (typeof str !== 'string' || !str.includes('&')) return str ?? '';
  return str.replace(/&(#x[0-9a-fA-F]+|#[0-9]+|[a-zA-Z]+);/g, (match, token) => {
    if (token[0] === '#') {
      const code =
        token[1] === 'x' || token[1] === 'X'
          ? Number.parseInt(token.slice(2), 16)
          : Number.parseInt(token.slice(1), 10);
      if (Number.isInteger(code) && code >= 0 && code <= 0x10ffff) {
        try {
          return String.fromCodePoint(code);
        } catch {
          return match;
        }
      }
      return match;
    }
    const lower = token.toLowerCase();
    return Object.prototype.hasOwnProperty.call(NAMED_ENTITIES, lower)
      ? NAMED_ENTITIES[lower]
      : match;
  });
}

/**
 * Convert an absolute URL (such as a sitemap `<loc>` with `https://thelongroadcricket.com`)
 * or relative path into a local path+query+hash starting with `/`.
 *
 * @param {string} urlOrPath
 * @returns {string}
 */
export function toLocalPath(urlOrPath) {
  const raw = String(urlOrPath || '').trim();
  if (!raw) return '/';
  if (/^https?:\/\//i.test(raw)) {
    try {
      const parsed = new URL(raw);
      return `${parsed.pathname || '/'}${parsed.search}${parsed.hash}`;
    } catch {
      return raw.startsWith('/') ? raw : `/${raw}`;
    }
  }
  return raw.startsWith('/') ? raw : `/${raw}`;
}

function parseTagAttrs(rawAttrStr) {
  const attrs = Object.create(null);
  const attrRe = /([a-zA-Z_:][\w:.-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
  let m;
  while ((m = attrRe.exec(rawAttrStr)) !== null) {
    const name = m[1].toLowerCase();
    const val = m[2] ?? m[3] ?? m[4] ?? '';
    attrs[name] = decodeHtmlEntities(val);
  }
  return attrs;
}

/**
 * Pure HTML metadata & structured-data parser.
 * Attribute-order independent; never swallows malformed JSON-LD blocks.
 *
 * @param {string} html
 */
export function parseHtml(html) {
  const text = String(html ?? '');

  // <title>
  const titleMatch = /<title\b[^>]*>([\s\S]*?)<\/title>/i.exec(text);
  const title = titleMatch
    ? decodeHtmlEntities(titleMatch[1]).replace(/\s+/g, ' ').trim()
    : null;

  // <link rel="canonical" href="...">
  let canonical = null;
  const linkRe = /<link\b([^>]*)>/gi;
  let lm;
  while ((lm = linkRe.exec(text)) !== null) {
    const attrs = parseTagAttrs(lm[1]);
    const relTokens = (attrs.rel || '').toLowerCase().split(/\s+/).filter(Boolean);
    if (relTokens.includes('canonical') && attrs.href) {
      canonical = attrs.href;
      break;
    }
  }

  // <meta name="robots" ...> and <meta property="og:image" ...>
  const robotsList = [];
  let ogImage = null;
  const metaRe = /<meta\b([^>]*)>/gi;
  let mm;
  while ((mm = metaRe.exec(text)) !== null) {
    const attrs = parseTagAttrs(mm[1]);
    const name = (attrs.name || '').toLowerCase();
    const property = (attrs.property || '').toLowerCase();
    if (name === 'robots' && typeof attrs.content === 'string') {
      robotsList.push(attrs.content.trim());
    }
    if (!ogImage && (property === 'og:image' || name === 'og:image') && attrs.content) {
      ogImage = attrs.content;
    }
  }
  const robots = robotsList.length > 0 ? robotsList.join(',') : null;

  // <script type="application/ld+json">
  const jsonLd = [];
  const jsonLdErrors = [];
  const scriptRe = /<script\b([^>]*)>([\s\S]*?)<\/script>/gi;
  let sm;
  let ldIndex = 0;
  while ((sm = scriptRe.exec(text)) !== null) {
    const attrs = parseTagAttrs(sm[1]);
    const mime = (attrs.type || '').split(';')[0].trim().toLowerCase();
    if (mime !== 'application/ld+json') continue;
    const body = sm[2];
    if (!body || !body.trim()) {
      jsonLdErrors.push({
        index: ldIndex,
        raw: '',
        error: 'Empty application/ld+json script block',
      });
    } else {
      try {
        jsonLd.push(JSON.parse(body));
      } catch (err) {
        jsonLdErrors.push({
          index: ldIndex,
          raw: body.slice(0, 300),
          error: err.message,
        });
      }
    }
    ldIndex += 1;
  }

  // <a href="...">
  const links = [];
  const anchorRe = /<a\b([^>]*)>/gi;
  let am;
  while ((am = anchorRe.exec(text)) !== null) {
    const attrs = parseTagAttrs(am[1]);
    if (typeof attrs.href === 'string') {
      links.push(attrs.href);
    }
  }

  return {
    title,
    canonical,
    robots,
    ogImage,
    jsonLd,
    jsonLdErrors,
    links,
  };
}

const UNESCAPED_AMP_RE = /&(?!(?:amp|lt|gt|quot|apos|#[0-9]+|#x[0-9a-fA-F]+);)/;
const XML_NAME_RE = /^[A-Za-z_][\w:.-]*$/;

function validateXmlAttributes(attrSegment, tagName, xmlErrors) {
  const len = attrSegment.length;
  let i = 0;
  const seen = new Set();

  while (i < len) {
    while (i < len && /\s/.test(attrSegment[i])) i += 1;
    if (i >= len) break;

    const nameStart = i;
    while (i < len && !/[\s=/>]/.test(attrSegment[i])) i += 1;
    const attrName = attrSegment.slice(nameStart, i);
    if (!XML_NAME_RE.test(attrName)) {
      xmlErrors.push(`Invalid attribute name "${attrName}" on <${tagName}>`);
      return;
    }
    if (seen.has(attrName)) {
      xmlErrors.push(`Duplicate attribute "${attrName}" on <${tagName}>`);
    }
    seen.add(attrName);

    while (i < len && /\s/.test(attrSegment[i])) i += 1;
    if (i >= len || attrSegment[i] !== '=') {
      xmlErrors.push(`Expected "=" after attribute "${attrName}" on <${tagName}>`);
      return;
    }
    i += 1;
    while (i < len && /\s/.test(attrSegment[i])) i += 1;

    const quote = attrSegment[i];
    if (quote !== '"' && quote !== "'") {
      xmlErrors.push(`Unquoted attribute "${attrName}" on <${tagName}>`);
      return;
    }
    i += 1;
    const valStart = i;
    const closeIdx = attrSegment.indexOf(quote, i);
    if (closeIdx === -1) {
      xmlErrors.push(`Unclosed quote for attribute "${attrName}" on <${tagName}>`);
      return;
    }
    const val = attrSegment.slice(valStart, closeIdx);
    if (val.includes('<')) {
      xmlErrors.push(`Unescaped "<" in attribute "${attrName}" on <${tagName}>`);
    }
    if (UNESCAPED_AMP_RE.test(val)) {
      xmlErrors.push(`Unescaped "&" in attribute "${attrName}" on <${tagName}>`);
    }
    i = closeIdx + 1;

    if (i < len && !/\s/.test(attrSegment[i])) {
      xmlErrors.push(`Missing whitespace after attribute "${attrName}" on <${tagName}>`);
      return;
    }
  }
}

/**
 * Linear O(N) non-backtracking XML well-formedness validator & `<loc>` extractor.
 * Safe and fast on 10,000-URL sitemap shards.
 *
 * @param {string} xmlText
 */
export function parseXml(xmlText) {
  let src = String(xmlText ?? '');
  if (src.charCodeAt(0) === 0xfeff) {
    src = src.slice(1);
  }

  const xmlErrors = [];
  const pushErr = (msg) => {
    if (xmlErrors.length < 50) xmlErrors.push(msg);
  };

  if (!/^\s*<\?xml\s+[^>]*version\s*=\s*["']1\.[01]["'][^>]*\?>/.test(src)) {
    pushErr('Missing or invalid XML declaration');
  }

  const len = src.length;
  const stack = [];
  const locs = [];
  let locParts = null;
  let locDepth = -1;
  let rootTag = null;
  let rootClosed = false;
  let pos = 0;

  while (pos < len) {
    const lt = src.indexOf('<', pos);
    if (lt === -1) {
      const trailing = src.slice(pos);
      if (trailing.trim().length > 0) {
        pushErr('Non-whitespace text outside root element');
      }
      break;
    }

    if (lt > pos) {
      const textSeg = src.slice(pos, lt);
      if (stack.length === 0) {
        if (textSeg.trim().length > 0) {
          pushErr('Non-whitespace text outside root element');
        }
      } else {
        if (UNESCAPED_AMP_RE.test(textSeg)) {
          pushErr('Unescaped "&" in XML text');
        }
        if (locParts !== null && stack.length === locDepth) {
          locParts.push(decodeHtmlEntities(textSeg));
        }
      }
    }

    // Comment <!-- ... -->
    if (src.startsWith('<!--', lt)) {
      const endComment = src.indexOf('-->', lt + 4);
      if (endComment === -1) {
        pushErr('Unclosed XML comment');
        break;
      }
      const commentBody = src.slice(lt + 4, endComment);
      if (commentBody.includes('--')) {
        pushErr('Illegal "--" inside XML comment');
      }
      pos = endComment + 3;
      continue;
    }

    // CDATA <![CDATA[ ... ]]>
    if (src.startsWith('<![CDATA[', lt)) {
      const endCdata = src.indexOf(']]>', lt + 9);
      if (endCdata === -1) {
        pushErr('Unclosed CDATA section');
        break;
      }
      if (stack.length === 0) {
        pushErr('CDATA section outside root element');
      } else if (locParts !== null && stack.length === locDepth) {
        locParts.push(src.slice(lt + 9, endCdata));
      }
      pos = endCdata + 3;
      continue;
    }

    // Processing instruction <? ... ?>
    if (src.startsWith('<?', lt)) {
      const endPi = src.indexOf('?>', lt + 2);
      if (endPi === -1) {
        pushErr('Unclosed processing instruction');
        break;
      }
      pos = endPi + 2;
      continue;
    }

    // DOCTYPE <!DOCTYPE ...>
    if (src.startsWith('<!DOCTYPE', lt) || src.startsWith('<!doctype', lt)) {
      const endDoc = src.indexOf('>', lt + 9);
      if (endDoc === -1) {
        pushErr('Unclosed DOCTYPE declaration');
        break;
      }
      pos = endDoc + 1;
      continue;
    }

    // Find closing '>' outside quoted attribute values
    let gt = -1;
    let inQuote = null;
    for (let k = lt + 1; k < len; k += 1) {
      const ch = src[k];
      if (inQuote) {
        if (ch === inQuote) inQuote = null;
      } else if (ch === '"' || ch === "'") {
        inQuote = ch;
      } else if (ch === '<') {
        pushErr('Unescaped "<" inside XML tag');
        gt = k - 1;
        break;
      } else if (ch === '>') {
        gt = k;
        break;
      }
    }

    if (gt === -1) {
      pushErr('Unclosed XML tag (missing ">")');
      break;
    }

    const inner = src.slice(lt + 1, gt);
    pos = gt + 1;

    // Closing tag </name>
    if (inner.startsWith('/')) {
      const closeName = inner.slice(1).trim();
      if (!XML_NAME_RE.test(closeName)) {
        pushErr(`Invalid closing XML tag "</${inner.slice(1)}>"`);
        continue;
      }
      if (stack.length === 0) {
        pushErr(`Unexpected closing tag </${closeName}> with empty stack`);
        continue;
      }
      const popped = stack.pop();
      if (popped !== closeName) {
        pushErr(`Mismatched closing tag </${closeName}> (expected </${popped}>)`);
      }
      if (locParts !== null && stack.length < locDepth) {
        if (popped === 'loc' && closeName === 'loc') {
          const rawLoc = locParts.length === 1 ? locParts[0] : locParts.join('');
          locs.push(rawLoc.trim());
        }
        locParts = null;
        locDepth = -1;
      }
      if (stack.length === 0) {
        rootClosed = true;
      }
      continue;
    }

    // Opening or self-closing tag
    const selfClosing = inner.endsWith('/');
    const trimmedInner = selfClosing ? inner.slice(0, -1) : inner;

    let nameEnd = 0;
    while (nameEnd < trimmedInner.length && !/\s/.test(trimmedInner[nameEnd])) {
      nameEnd += 1;
    }
    const tagName = trimmedInner.slice(0, nameEnd);
    const attrPart = trimmedInner.slice(nameEnd);

    if (!XML_NAME_RE.test(tagName)) {
      pushErr(`Invalid opening XML tag "<${tagName}>"`);
      continue;
    }

    if (stack.length === 0) {
      if (rootClosed || rootTag !== null) {
        pushErr(`Multiple root elements ("${rootTag}" and "${tagName}")`);
      } else {
        rootTag = tagName;
      }
    }

    if (attrPart.trim().length > 0) {
      validateXmlAttributes(attrPart, tagName, xmlErrors);
    }

    if (selfClosing) {
      if (stack.length === 0) {
        rootClosed = true;
      }
    } else {
      stack.push(tagName);
      if (tagName === 'loc' && locParts === null) {
        locParts = [];
        locDepth = stack.length;
      }
    }
  }

  if (rootTag === null) {
    pushErr('Empty XML document (no root element)');
  }
  if (stack.length > 0) {
    pushErr(`Unclosed XML tag(s): ${stack.join(', ')}`);
  }

  return {
    locs,
    rootTag,
    wellFormed: xmlErrors.length === 0 && rootTag !== null,
    xmlErrors,
  };
}

/**
 * Linear O(N) RFC-4180 CSV parser supporting leading `#` comment lines,
 * CRLF/LF endings, quoted commas/newlines, and `""` escaped quotes.
 *
 * @param {string} csvText
 */
export function parseCsv(csvText) {
  let text = String(csvText ?? '');
  if (text.charCodeAt(0) === 0xfeff) {
    text = text.slice(1);
  }

  const len = text.length;
  let i = 0;
  const comments = [];
  const parseErrors = [];
  const pushErr = (msg) => {
    if (parseErrors.length < 50) parseErrors.push(msg);
  };

  // Consume leading '#' comment lines and blank lines before the header
  while (i < len) {
    const ch = text.charCodeAt(i);
    if (ch === 35) {
      const start = i;
      while (i < len && text.charCodeAt(i) !== 10 && text.charCodeAt(i) !== 13) {
        i += 1;
      }
      comments.push(text.slice(start, i));
      if (i < len && text.charCodeAt(i) === 13) i += 1;
      if (i < len && text.charCodeAt(i) === 10) i += 1;
    } else if (ch === 13 || ch === 10) {
      if (ch === 13 && i + 1 < len && text.charCodeAt(i + 1) === 10) {
        i += 2;
      } else {
        i += 1;
      }
    } else {
      break;
    }
  }

  const records = [];
  let row = [];
  let fieldParts = [];
  let inQuotes = false;
  let atFieldStart = true;
  let segStart = i;

  const flushField = (endIdx) => {
    if (endIdx > segStart) {
      fieldParts.push(text.slice(segStart, endIdx));
    }
    row.push(fieldParts.length === 1 ? fieldParts[0] : fieldParts.join(''));
    fieldParts = [];
    atFieldStart = true;
  };

  while (i < len) {
    const ch = text.charCodeAt(i);
    if (inQuotes) {
      if (ch === 34) {
        if (i + 1 < len && text.charCodeAt(i + 1) === 34) {
          // Escaped "" inside quotes
          fieldParts.push(text.slice(segStart, i), '"');
          i += 2;
          segStart = i;
        } else {
          // Closing quote
          if (i > segStart) fieldParts.push(text.slice(segStart, i));
          inQuotes = false;
          i += 1;
          segStart = i;
          // Next char must be ',', '\r', '\n', or EOF
          if (i < len) {
            const next = text.charCodeAt(i);
            if (next !== 44 && next !== 13 && next !== 10) {
              pushErr(`Unexpected character "${text[i]}" after closing quote at offset ${i}`);
            }
          }
        }
      } else {
        i += 1;
      }
    } else if (ch === 34 && atFieldStart) {
      inQuotes = true;
      atFieldStart = false;
      i += 1;
      segStart = i;
    } else if (ch === 44) {
      flushField(i);
      i += 1;
      segStart = i;
    } else if (ch === 13 || ch === 10) {
      flushField(i);
      records.push(row);
      row = [];
      if (ch === 13 && i + 1 < len && text.charCodeAt(i + 1) === 10) {
        i += 2;
      } else {
        i += 1;
      }
      segStart = i;
    } else {
      atFieldStart = false;
      i += 1;
    }
  }

  if (inQuotes) {
    pushErr('Unclosed quoted CSV field at EOF');
  }

  // Finalize trailing record if non-empty
  if (row.length > 0 || fieldParts.length > 0 || i > segStart || !atFieldStart) {
    flushField(i);
    records.push(row);
  }

  if (records.length === 0) {
    return { comments, columns: [], rows: [], parseErrors };
  }

  const columns = records[0];
  const rows = [];
  for (let r = 1; r < records.length; r += 1) {
    const rec = records[r];
    if (rec.length === 1 && rec[0] === '' && columns.length > 1) {
      // Skip stray blank trailing line if present
      continue;
    }
    if (rec.length !== columns.length) {
      pushErr(
        `CSV row ${r + 1} has ${rec.length} column(s), expected ${columns.length}`,
      );
    }
    const obj = Object.create(null);
    for (let c = 0; c < columns.length; c += 1) {
      obj[columns[c]] = rec[c] ?? '';
    }
    rows.push(obj);
  }

  return { comments, columns, rows, parseErrors };
}

const PNG_MAGIC_HEX = '89504e470d0a1a0a';

/**
 * Pure PNG signature & IHDR dimension validator (1200x630 OpenGraph cards).
 *
 * @param {Buffer | Uint8Array | ArrayBuffer} buf
 */
export function parsePng(buf) {
  const buffer = Buffer.isBuffer(buf)
    ? buf
    : buf instanceof ArrayBuffer
      ? Buffer.from(buf)
      : Buffer.from(buf || []);
  const byteLength = buffer.length;
  const validSignature =
    byteLength >= 8 && buffer.subarray(0, 8).toString('hex') === PNG_MAGIC_HEX;

  let ihdrType = null;
  let width = null;
  let height = null;

  if (validSignature && byteLength >= 24) {
    const ihdrLength = buffer.readUInt32BE(8);
    ihdrType = buffer.subarray(12, 16).toString('ascii');
    if (ihdrType === 'IHDR' && ihdrLength === 13) {
      width = buffer.readUInt32BE(16);
      height = buffer.readUInt32BE(20);
    }
  }

  const validOgDimensions =
    validSignature && ihdrType === 'IHDR' && width === 1200 && height === 630;

  return {
    byteLength,
    validSignature,
    ihdrType,
    width,
    height,
    validOgDimensions,
  };
}

function resolveRequestUrl(baseUrl, pathOrUrl) {
  const raw = String(pathOrUrl ?? '/');
  if (/^https?:\/\//i.test(raw)) {
    return raw;
  }
  const cleanBase = String(baseUrl || '').replace(/\/+$/, '');
  const cleanPath = raw.startsWith('/') ? raw : `/${raw}`;
  return `${cleanBase}${cleanPath}`;
}

/**
 * Low-level HTTP fetch wrapper returning status, lowercase headers object, url, and Buffer body.
 * Never throws on non-2xx HTTP responses.
 *
 * @param {string} baseUrl
 * @param {string} pathOrUrl
 * @param {object} [opts]
 */
export async function requestRaw(baseUrl, pathOrUrl, opts = {}) {
  const url = resolveRequestUrl(baseUrl, pathOrUrl);
  const method = opts.method || 'GET';
  const headers = opts.headers || {};
  const timeoutMs = opts.timeoutMs ?? 15_000;
  const redirect = opts.redirect ?? 'manual';

  const res = await fetch(url, {
    method,
    headers,
    redirect,
    signal: AbortSignal.timeout(timeoutMs),
  });

  const normalizedHeaders = Object.create(null);
  for (const [k, v] of res.headers.entries()) {
    normalizedHeaders[k.toLowerCase()] = v;
  }

  const arrayBuf = await res.arrayBuffer();
  const buffer = Buffer.from(arrayBuf);

  return {
    status: res.status,
    headers: normalizedHeaders,
    url: res.url || url,
    buffer,
  };
}

export async function getText(baseUrl, pathOrUrl, opts = {}) {
  const raw = await requestRaw(baseUrl, pathOrUrl, opts);
  return {
    status: raw.status,
    headers: raw.headers,
    url: raw.url,
    text: raw.buffer.toString('utf8'),
  };
}

export async function getHtml(baseUrl, pathOrUrl, opts = {}) {
  const raw = await requestRaw(baseUrl, pathOrUrl, opts);
  const text = raw.buffer.toString('utf8');
  return {
    status: raw.status,
    headers: raw.headers,
    url: raw.url,
    text,
    ...parseHtml(text),
  };
}

export async function getJson(baseUrl, pathOrUrl, opts = {}) {
  const raw = await requestRaw(baseUrl, pathOrUrl, opts);
  const text = raw.buffer.toString('utf8');
  let data = null;
  let parseError = null;
  try {
    data = JSON.parse(text);
  } catch (err) {
    parseError = err.message;
  }
  return {
    status: raw.status,
    headers: raw.headers,
    url: raw.url,
    text,
    data,
    parseError,
  };
}

export async function getXml(baseUrl, pathOrUrl, opts = {}) {
  const raw = await requestRaw(baseUrl, pathOrUrl, {
    timeoutMs: 30_000,
    ...opts,
  });
  const text = raw.buffer.toString('utf8');
  return {
    status: raw.status,
    headers: raw.headers,
    url: raw.url,
    text,
    ...parseXml(text),
  };
}

export async function getCsv(baseUrl, pathOrUrl, opts = {}) {
  const raw = await requestRaw(baseUrl, pathOrUrl, {
    timeoutMs: 60_000,
    ...opts,
  });
  const text = raw.buffer.toString('utf8');
  return {
    status: raw.status,
    headers: raw.headers,
    url: raw.url,
    text,
    ...parseCsv(text),
  };
}

export async function getPng(baseUrl, pathOrUrl, opts = {}) {
  const raw = await requestRaw(baseUrl, pathOrUrl, {
    timeoutMs: 20_000,
    ...opts,
  });
  return {
    status: raw.status,
    headers: raw.headers,
    url: raw.url,
    ...parsePng(raw.buffer),
  };
}
