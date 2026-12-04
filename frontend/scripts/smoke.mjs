/**
 * Browser smoke test for the Quasar SPA.
 *
 * Requires a running backend (uvicorn app.main:app) and a Chromium-based
 * browser. Uses the Edge/Chrome channel so it does not download a browser.
 *
 *   npm run smoke
 */
import { readFileSync, mkdirSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { chromium } from 'playwright'

const here = dirname(fileURLToPath(import.meta.url))
const root = resolve(here, '..', '..')
const base = process.env.DI_BASE_URL || 'http://127.0.0.1:8000'
const screenshots = resolve(root, 'docs', 'screenshots')
mkdirSync(screenshots, { recursive: true })

const errors = []

async function main() {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
  page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(`console: ${message.text()}`)
  })

  // 1. The root redirects to the SPA.
  const classic = await page.request.get(`${base}/`)
  if (classic.status() !== 200) throw new Error(`root returned ${classic.status()}`)

  // 2. Inbox renders with seeded documents.
  await page.goto(`${base}/app/`, { waitUntil: 'networkidle' })
  await page.waitForSelector('table tbody tr', { timeout: 15_000 })
  const rowCount = await page.locator('table tbody tr').count()
  if (rowCount < 1) throw new Error('inbox table is empty')
  if ((await page.locator('.upload-zone').count()) !== 1) {
    throw new Error('upload dropzone is missing')
  }
  if ((await page.locator('input[type="file"]').count()) !== 1) {
    throw new Error('upload file input is missing')
  }
  await page.screenshot({ path: resolve(screenshots, 'inbox.png'), fullPage: false })
  console.log(`inbox: ${rowCount} row(s)`)

  // 3. Upload a synthetic invoice through the API, then review it in the UI.
  // A unique trailing comment changes the SHA-256. Different candidates are
  // tried because duplicate invoice numbers are (correctly) blocked by the
  // duplicate rule once a previous run approved the same invoice.
  const candidates = [
    'dev/001-classic_iva21.pdf',
    'dev/020-classic_iva21.pdf',
    'dev/002-classic_iva105.pdf',
    'dev/021-classic_iva105.pdf',
    'dev/004-discount.pdf',
    'dev/022-discount.pdf',
    'dev/005-usd.pdf',
    'dev/019-eur.pdf',
    'holdout/029-classic_iva21.pdf',
    'holdout/030-classic_iva105.pdf',
  ]

  let id
  let detail
  for (const candidate of candidates) {
    const pdf = readFileSync(resolve(root, 'eval', 'dataset', candidate))
    const buffer = Buffer.concat([pdf, Buffer.from(`\n% smoke-${Date.now()}\n`, 'latin1')])
    const upload = await page.request.post(`${base}/api/documents`, {
      multipart: { file: { name: 'spa-e2e.pdf', mimeType: 'application/pdf', buffer } },
    })
    if (!upload.ok()) throw new Error(`upload failed: ${upload.status()} ${await upload.text()}`)
    id = (await upload.json()).id

    detail = undefined
    for (let attempt = 0; attempt < 40; attempt += 1) {
      const response = await page.request.get(`${base}/api/documents/${id}`)
      detail = await response.json()
      if (!['uploaded', 'processing'].includes(detail.status)) break
      await page.waitForTimeout(300)
    }
    if (detail.status === 'needs_review' && detail.approvable) break
    console.log(`skipping ${candidate} (status ${detail.status}, approvable ${detail.approvable})`)
    id = undefined
  }
  if (!id || !detail) {
    throw new Error('No approvable candidate left; reset the demo database and retry.')
  }

  await page.goto(`${base}/app/documents/${id}`, { waitUntil: 'networkidle' })
  await page.waitForSelector('text=Datos extraídos', { timeout: 15_000 })
  if ((await page.locator('iframe.pdf-frame').count()) !== 1) throw new Error('PDF iframe missing')
  await page.screenshot({ path: resolve(screenshots, 'review.png'), fullPage: false })
  console.log('review: rendered with PDF and fields')

  // 4. Approve through the SPA (corrections + approval in one request).
  await page.getByRole('button', { name: 'Aprobar', exact: true }).click()
  await page.waitForSelector('text=Aprobado', { timeout: 15_000 })
  const approved = await (await page.request.get(`${base}/api/documents/${id}`)).json()
  if (approved.status !== 'approved') throw new Error(`approval failed: ${approved.status}`)
  console.log('review: approved through the SPA')

  // 5. Metrics page.
  await page.goto(`${base}/app/metrics`, { waitUntil: 'networkidle' })
  await page.waitForSelector('text=Métricas y evaluación', { timeout: 15_000 })
  await page.screenshot({ path: resolve(screenshots, 'metrics.png'), fullPage: false })
  console.log('metrics: rendered')

  // 6. A deep link must fall back to index.html (history mode).
  const deep = await page.request.get(`${base}/app/documents/${id}`)
  if (!deep.ok()) throw new Error(`deep link returned ${deep.status()}`)

  await browser.close()

  if (errors.length) {
    console.error('Browser errors:')
    for (const error of errors) console.error(` - ${error}`)
    process.exit(1)
  }
  console.log('OK: no browser errors')
}

main().catch(async (error) => {
  console.error(error)
  process.exit(1)
})
