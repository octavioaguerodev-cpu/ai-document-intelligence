import { readFileSync } from 'node:fs'

import { chromium } from 'playwright'

const base = 'http://127.0.0.1:8010'
const browser = await chromium.launch({ channel: 'msedge', headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
page.on('pageerror', (e) => errors.push(e.message))
page.on('console', (m) => {
  if (m.type() === 'error') errors.push(m.text())
})

await page.goto(`${base}/app/`, { waitUntil: 'networkidle' })
console.log('after guard:', page.url())
if (!page.url().includes('/app/login')) throw new Error('guard did not redirect to login')

await page.locator('input[type="password"]').fill('test-token')
await page.getByRole('button', { name: 'Ingresar' }).click()
await page.waitForURL(`${base}/app/`, { timeout: 10_000 })
await page.waitForSelector('text=Documentos')
console.log('login ok:', page.url())

const pdf = readFileSync('../eval/dataset/dev/001-classic_iva21.pdf')
const buffer = Buffer.concat([pdf, Buffer.from(`\n% auth-${Date.now()}\n`, 'latin1')])
const upload = await page.request.post(`${base}/api/documents`, {
  multipart: { file: { name: 'auth.pdf', mimeType: 'application/pdf', buffer } },
})
if (!upload.ok()) throw new Error(`upload failed ${upload.status()}`)
const { id } = await upload.json()

let detail
for (let i = 0; i < 40; i += 1) {
  detail = await (await page.request.get(`${base}/api/documents/${id}`)).json()
  if (!['uploaded', 'processing'].includes(detail.status)) break
  await page.waitForTimeout(300)
}

await page.goto(`${base}/app/documents/${id}`, { waitUntil: 'networkidle' })
await page.waitForSelector('text=Datos extraídos')
const frameStatus = await page.evaluate(async (url) => {
  const response = await fetch(url)
  return response.status
}, detail.pdf_url)
console.log('pdf fetch inside browser:', frameStatus)
if (frameStatus !== 200) throw new Error('signed PDF requires the session cookie and failed')

await page.getByRole('button', { name: 'Aprobar', exact: true }).click()
await page.waitForSelector('text=Aprobado', { timeout: 15_000 })
console.log('approval with auth ok')

await browser.close()
if (errors.length) {
  console.error('errors:', errors)
  process.exit(1)
}
console.log('AUTH SMOKE OK')
