import type { PaginatedResult } from './types';

export const DEFAULT_PAGE_SIZE = 50;
export const MAX_PAGE_SIZE = 200;

export function parsePageParam(raw: string | null | undefined): number {
  if (!raw) return 1;
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed) || /^0+$/.test(trimmed)) return 1;
  const parsed = Number.parseInt(trimmed, 10);
  if (!Number.isSafeInteger(parsed)) return Number.MAX_SAFE_INTEGER;
  return parsed;
}

export function normalizePage(page: number | undefined): number {
  if (page === undefined || !Number.isFinite(page) || page < 1) return 1;
  return Math.min(Math.trunc(page), Number.MAX_SAFE_INTEGER);
}

export function clampPageSize(
  raw: number | undefined,
  fallback = DEFAULT_PAGE_SIZE,
  min = 1,
  max = MAX_PAGE_SIZE,
): number {
  if (raw === undefined || !Number.isFinite(raw)) return fallback;
  return Math.min(Math.max(Math.trunc(raw), min), max);
}

export function clampPage(page: number | undefined, totalPages: number): number {
  const safeTotal = Math.max(1, Number.isFinite(totalPages) ? Math.trunc(totalPages) : 1);
  if (page === undefined || !Number.isFinite(page) || page < 1) return 1;
  return Math.min(Math.trunc(page), safeTotal);
}

export function getPrevPage(page: number, totalPages: number): number | undefined {
  const reqPage = normalizePage(page);
  if (reqPage <= 1) return undefined;
  const safeTotal = Math.max(1, Number.isFinite(totalPages) ? Math.trunc(totalPages) : 1);
  return reqPage > safeTotal ? safeTotal : reqPage - 1;
}

export function buildPaginatedResult<T>(
  items: T[],
  total: number,
  page: number,
  pageSize: number,
): PaginatedResult<T> {
  const safeSize = clampPageSize(pageSize);
  const safeTotal = Math.max(0, Number.isFinite(total) ? Math.trunc(total) : 0);
  const totalPages = Math.max(1, Math.ceil(safeTotal / safeSize));
  const resolvedPage = safeTotal === 0 ? 1 : normalizePage(page);
  return {
    items,
    total: safeTotal,
    page: resolvedPage,
    pageSize: safeSize,
    totalPages,
  };
}

export function emptyPaginatedResult<T>(pageSize = DEFAULT_PAGE_SIZE): PaginatedResult<T> {
  return {
    items: [],
    total: 0,
    page: 1,
    pageSize: clampPageSize(pageSize),
    totalPages: 1,
  };
}

export function paginateArray<T>(
  items: readonly T[],
  page = 1,
  pageSize = DEFAULT_PAGE_SIZE,
): PaginatedResult<T> {
  const safeSize = clampPageSize(pageSize);
  const total = items.length;
  if (total === 0) {
    return {
      items: [],
      total: 0,
      page: 1,
      pageSize: safeSize,
      totalPages: 1,
    };
  }
  const totalPages = Math.max(1, Math.ceil(total / safeSize));
  const reqPage = normalizePage(page);
  if (reqPage > totalPages) {
    return {
      items: [],
      total,
      page: reqPage,
      pageSize: safeSize,
      totalPages,
    };
  }
  const start = (reqPage - 1) * safeSize;
  return {
    items: items.slice(start, start + safeSize),
    total,
    page: reqPage,
    pageSize: safeSize,
    totalPages,
  };
}

export interface ShowingRange {
  from: number;
  to: number;
  total: number;
}

export function computeShowingRange(page: number, pageSize: number, total: number): ShowingRange {
  if (total <= 0) return { from: 0, to: 0, total: 0 };
  const safeSize = Math.max(1, Math.trunc(pageSize));
  const totalPages = Math.max(1, Math.ceil(total / safeSize));
  const reqPage = normalizePage(page);
  if (reqPage > totalPages) return { from: 0, to: 0, total };
  const from = (reqPage - 1) * safeSize + 1;
  const to = Math.min(reqPage * safeSize, total);
  return { from, to, total };
}

export type PageWindowToken = number | 'ellipsis';

/**
 * Generates compact page numbers around current page: e.g. [1, 'ellipsis', 4, 5, 6, 'ellipsis', 20].
 */
export function computePageWindow(
  page: number,
  totalPages: number,
  delta = 2,
): PageWindowToken[] {
  const safeTotal = Math.max(1, Math.trunc(totalPages));
  const safePage = clampPage(page, safeTotal);
  if (safeTotal <= 7) {
    return Array.from({ length: safeTotal }, (_, i) => i + 1);
  }
  const pages = new Set<number>([1, safeTotal]);
  for (
    let p = Math.max(1, safePage - delta);
    p <= Math.min(safeTotal, safePage + delta);
    p += 1
  ) {
    pages.add(p);
  }
  const sorted = Array.from(pages).sort((a, b) => a - b);
  const tokens: PageWindowToken[] = [];
  for (let i = 0; i < sorted.length; i += 1) {
    if (i > 0 && sorted[i] - sorted[i - 1] > 1) {
      tokens.push('ellipsis');
    }
    tokens.push(sorted[i]);
  }
  return tokens;
}

/**
 * Builds a deterministic URL preserving active filters while omitting empty/default values and page=1.
 */
export function buildPaginatedUrl(
  basePath: string,
  params: Record<string, string | number | undefined | null>,
  targetPage: number,
  pageParamName = 'page',
  defaults: Record<string, string> = {},
): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (k === pageParamName) continue;
    if (v === undefined || v === null) continue;
    const str = String(v).trim();
    if (!str) continue;
    if (defaults[k] !== undefined && str === defaults[k]) continue;
    sp.set(k, str);
  }
  if (targetPage > 1) {
    sp.set(pageParamName, String(Math.trunc(targetPage)));
  }
  const qs = sp.toString();
  return qs ? `${basePath}?${qs}` : basePath;
}
