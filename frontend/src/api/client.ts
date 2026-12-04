import { demoApi } from './demo'
import { realApi } from './real'

import type { ApiClient } from './types'

export const DEMO_MODE = import.meta.env.VITE_DEMO === '1'

/**
 * One interface, two implementations. The real client talks to FastAPI; the
 * demo client serves synthetic data from the browser so the site can be hosted
 * as static files (Cloudflare Pages) with no backend.
 */
export const api: ApiClient = DEMO_MODE ? demoApi : realApi
