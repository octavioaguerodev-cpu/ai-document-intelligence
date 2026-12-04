import { fileURLToPath, URL } from 'node:url'

import { quasar, transformAssetUrls } from '@quasar/vite-plugin'
import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  // npm run build        -> base /app/ (served by FastAPI)
  // npm run build:demo   -> base /     (static demo, e.g. Cloudflare Pages)
  const env = loadEnv(mode, process.cwd(), 'VITE_')
  const demo = env.VITE_DEMO === '1'

  return {
    base: demo ? '/' : '/app/',
    plugins: [vue({ template: { transformAssetUrls } }), quasar()],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    server: {
      port: 9000,
      strictPort: true,
      proxy: {
        '/api': {
          target: process.env.VITE_API_TARGET || 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
    build: {
      outDir: demo ? 'dist-demo' : 'dist',
      sourcemap: false,
      // Inline fonts in the demo build so the artifact is text-only and can be
      // uploaded to static hosts that do not accept binary file parts.
      assetsInlineLimit: demo ? 300_000 : 4_096,
    },
  }
})
