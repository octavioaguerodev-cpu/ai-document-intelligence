import { createRouter, createWebHistory } from 'vue-router'

import MainLayout from '@/layouts/MainLayout.vue'
import InboxPage from '@/pages/InboxPage.vue'
import LoginPage from '@/pages/LoginPage.vue'
import MetricsPage from '@/pages/MetricsPage.vue'
import NotFoundPage from '@/pages/NotFoundPage.vue'
import ReviewPage from '@/pages/ReviewPage.vue'
import { useSessionStore } from '@/stores/session'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/',
      component: MainLayout,
      children: [
        { path: '', name: 'inbox', component: InboxPage },
        { path: 'documents/:id', name: 'review', component: ReviewPage, props: true },
        { path: 'metrics', name: 'metrics', component: MetricsPage },
      ],
    },
    { path: '/login', name: 'login', component: LoginPage },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundPage },
  ],
})

router.beforeEach(async (to) => {
  const session = useSessionStore()
  try {
    await session.load()
  } catch {
    // Backend unreachable: let the page render and show the real error.
    return true
  }
  if (session.required && !session.authenticated && to.name !== 'login') {
    return { name: 'login', query: { next: to.fullPath } }
  }
  if (to.name === 'login' && (!session.required || session.authenticated)) {
    return { name: 'inbox' }
  }
  return true
})

export default router
