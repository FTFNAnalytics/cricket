import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  buildPaginatedResult,
  buildPaginatedUrl,
  clampPage,
  clampPageSize,
  computePageWindow,
  computeShowingRange,
  emptyPaginatedResult,
  getPrevPage,
  normalizePage,
  paginateArray,
  parsePageParam,
} from '../../src/lib/pagination';

describe('pagination utilities', () => {
  it('parsePageParam clamps missing, invalid, negative, zero, and decimal inputs to 1 and caps huge integers at MAX_SAFE_INTEGER', () => {
    assert.equal(parsePageParam(null), 1);
    assert.equal(parsePageParam(undefined), 1);
    assert.equal(parsePageParam(''), 1);
    assert.equal(parsePageParam('0'), 1);
    assert.equal(parsePageParam('000'), 1);
    assert.equal(parsePageParam('-5'), 1);
    assert.equal(parsePageParam('abc'), 1);
    assert.equal(parsePageParam('1.5'), 1);
    assert.equal(parsePageParam(' 7 '), 7);
    assert.equal(parsePageParam('42'), 42);
    assert.equal(parsePageParam('999999'), 999999);
    assert.equal(parsePageParam('99999999999999999999'), Number.MAX_SAFE_INTEGER);
  });

  it('normalizePage and getPrevPage handle invalid, in-range, and out-of-range pages honestly', () => {
    assert.equal(normalizePage(undefined), 1);
    assert.equal(normalizePage(-5), 1);
    assert.equal(normalizePage(0), 1);
    assert.equal(normalizePage(Number.NaN), 1);
    assert.equal(normalizePage(Number.POSITIVE_INFINITY), 1);
    assert.equal(normalizePage(999999), 999999);

    assert.equal(getPrevPage(1, 5), undefined);
    assert.equal(getPrevPage(3, 5), 2);
    assert.equal(getPrevPage(999999, 5), 5);
  });

  it('clampPageSize enforces bounds and handles undefined/NaN', () => {
    assert.equal(clampPageSize(undefined), 50);
    assert.equal(clampPageSize(Number.NaN, 25), 25);
    assert.equal(clampPageSize(0, 50, 10, 200), 10);
    assert.equal(clampPageSize(500, 50, 10, 200), 200);
    assert.equal(clampPageSize(30.9, 50, 10, 200), 30);
  });

  it('clampPage enforces [1, totalPages]', () => {
    assert.equal(clampPage(undefined, 10), 1);
    assert.equal(clampPage(-3, 10), 1);
    assert.equal(clampPage(0, 10), 1);
    assert.equal(clampPage(999, 10), 10);
    assert.equal(clampPage(5, 10), 5);
    assert.equal(clampPage(5, 0), 1);
  });

  it('paginateArray handles empty, single-page, multi-page, and honest empty out-of-range pages', () => {
    const empty = paginateArray([], 3, 20);
    assert.deepEqual(empty, { items: [], total: 0, page: 1, pageSize: 20, totalPages: 1 });

    const data = Array.from({ length: 12 }, (_, i) => i + 1);
    const p1 = paginateArray(data, 1, 5);
    assert.deepEqual(p1, { items: [1, 2, 3, 4, 5], total: 12, page: 1, pageSize: 5, totalPages: 3 });

    const pOut = paginateArray(data, 99, 5);
    assert.deepEqual(pOut, { items: [], total: 12, page: 99, pageSize: 5, totalPages: 3 });
  });

  it('buildPaginatedResult and emptyPaginatedResult preserve out-of-range page and exact totalPages', () => {
    const res = buildPaginatedResult(['a', 'b'], 101, 2, 50);
    assert.equal(res.totalPages, 3);
    assert.equal(res.page, 2);

    const outOfRange = buildPaginatedResult([], 120, 99, 50);
    assert.deepEqual(outOfRange, { items: [], total: 120, page: 99, pageSize: 50, totalPages: 3 });

    const empty = emptyPaginatedResult(25);
    assert.deepEqual(empty, { items: [], total: 0, page: 1, pageSize: 25, totalPages: 1 });
  });

  it('computeShowingRange returns honest 1-indexed ranges and 0-0 for out-of-range pages', () => {
    assert.deepEqual(computeShowingRange(1, 50, 0), { from: 0, to: 0, total: 0 });
    assert.deepEqual(computeShowingRange(1, 50, 120), { from: 1, to: 50, total: 120 });
    assert.deepEqual(computeShowingRange(3, 50, 120), { from: 101, to: 120, total: 120 });
    assert.deepEqual(computeShowingRange(99, 50, 120), { from: 0, to: 0, total: 120 });
  });

  it('computePageWindow produces compact ellipsis windows around active page', () => {
    assert.deepEqual(computePageWindow(1, 5), [1, 2, 3, 4, 5]);
    assert.deepEqual(computePageWindow(1, 20), [1, 2, 3, 'ellipsis', 20]);
    assert.deepEqual(computePageWindow(10, 20), [1, 'ellipsis', 8, 9, 10, 11, 12, 'ellipsis', 20]);
    assert.deepEqual(computePageWindow(20, 20), [1, 'ellipsis', 18, 19, 20]);
  });

  it('buildPaginatedUrl preserves non-default filters and omits page=1', () => {
    assert.equal(
      buildPaginatedUrl('/players', { format: 'test', gender: 'all' }, 1, 'page', { gender: 'all' }),
      '/players?format=test',
    );
    assert.equal(
      buildPaginatedUrl('/players', { format: 'test', gender: 'women' }, 3, 'page', { gender: 'all' }),
      '/players?format=test&gender=women&page=3',
    );
    assert.equal(
      buildPaginatedUrl('/players', { format: 'all' }, 1, 'page', { format: 'all' }),
      '/players',
    );
  });
});
