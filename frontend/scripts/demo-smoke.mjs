import { chromium } from 'playwright'

const base = process.env.DEMO_URL || 'http://localhost:4173'
const browser = await chromium.launch({ channel: 'msedge', headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`))
page.on('console', (message) => {
  if (message.type() === 'error') errors.push(`console: ${message.text()}`)
})

await page.goto(`${base}/`, { waitUntil: 'networkidle' })
await page.waitForSelector('table tbody tr', { timeout: 15_000 })
console.log('rows:', await page.locator('table tbody tr').count())
await page.screenshot({ path: 'demo-inbox.png' })

// Open the clean demo invoice (approvable) and approve it.
await page.getByText('demo-01-classic_iva21.pdf').click()
await page.waitForSelector('text=Datos extraídos', { timeout: 15_000 })
console.log('review url:', page.url())

// Evidence dialog for the invoice number.
const evidenceButtons = page.locator('button').filter({ hasText: 'my_location' })
console.log('evidence buttons:', await evidenceButtons.count())
if ((await evidenceButtons.count()) > 0) {
  await evidenceButtons.first().click()
  await page.waitForSelector('.q-dialog img', { timeout: 10_000 })
  const src = await page.locator('.q-dialog img').first().getAttribute('src')
  console.log('evidence img data uri:', Boolean(src?.startsWith('data:image/png;base64,')))
  await page.keyboard.press('Escape')
  await page.waitForTimeout(400)
}

await page.getByRole('button', { name: 'Aprobar', exact: true }).click()
await page.waitForSelector('text=Aprobado', { timeout: 10_000 })
if ((await page.getByRole('button', { name: 'Aprobar', exact: true }).count()) > 0) {
  throw new Error('demo actions were not updated after approval')
}
console.log('approved in demo, actions hidden')

await page.screenshot({ path: 'demo-review.png' })

// Dark mode.
await page.getByRole('button', { name: 'dark_mode' }).click().catch(async () => {
  await page.locator('header button').last().click()
})
await page.waitForTimeout(500)
await page.screenshot({ path: 'demo-dark.png' })

await page.goto(`${base}/metrics`, { waitUntil: 'networkidle' })
await page.waitForSelector('text=Métricas y evaluación', { timeout: 15_000 })
console.log('metrics ok')

await browser.close()
if (errors.length) {
  console.error(errors)
  process.exit(1)
}
console.log('DEMO SMOKE OK')
