export const SITEMAP_SHARD_SIZE = 10000;
export const MAX_SITEMAP_OFFSET = 2_147_483_647;

export function escapeXml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

export function parseSitemapPage(raw: string | undefined | null): number | null {
  if (!raw || !/^[1-9]\d*$/.test(raw)) return null;
  const parsed = Number.parseInt(raw, 10);
  if (!Number.isSafeInteger(parsed) || parsed < 1) return null;
  return parsed;
}

export function computeSafeSitemapOffset(page: number, pageSize: number): number | null {
  if (!Number.isSafeInteger(page) || page < 1) return null;
  const safeSize = Math.max(1, Math.trunc(pageSize));
  if (!Number.isSafeInteger(safeSize) || safeSize < 1) return null;
  const offset = (page - 1) * safeSize;
  if (!Number.isSafeInteger(offset) || offset < 0 || offset > MAX_SITEMAP_OFFSET) {
    return null;
  }
  return offset;
}

export function buildSitemapIndexXml(locs: readonly string[], lastmodIso: string): string {
  const safeLastmod = escapeXml(lastmodIso);
  const body = locs
    .map(
      (loc) =>
        `  <sitemap><loc>${escapeXml(loc)}</loc><lastmod>${safeLastmod}</lastmod></sitemap>`,
    )
    .join('\n');
  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    body,
    '</sitemapindex>',
  ].join('\n');
}

export function buildUrlSetXml(locs: readonly string[]): string {
  const body = locs.map((loc) => `  <url><loc>${escapeXml(loc)}</loc></url>`).join('\n');
  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    body,
    '</urlset>',
  ].join('\n');
}
