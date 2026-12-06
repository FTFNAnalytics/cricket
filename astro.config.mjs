import { defineConfig } from 'astro/config';
import node from '@astrojs/node';

const siteUrl =
  process.env.SITE_URL ||
  process.env.PUBLIC_SITE_URL ||
  'https://thelongroadcricket.com';

export default defineConfig({
  output: 'server',
  adapter: node({
    mode: 'standalone',
  }),
  site: siteUrl,
  trailingSlash: 'never',
  security: {
    checkOrigin: true,
  },
});
