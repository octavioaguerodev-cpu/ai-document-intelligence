import { createPinia } from 'pinia'
import { Dialog, Dark, Loading, Notify, Quasar } from 'quasar'
import { createApp } from 'vue'

import '@quasar/extras/material-icons/material-icons.css'
import 'quasar/src/css/index.sass'
import './css/app.scss'

import App from './App.vue'
import router from './router'

const app = createApp(App)

app.use(Quasar, {
  plugins: { Notify, Dialog, Dark, Loading },
})

const savedTheme = localStorage.getItem('di-dark')
if (savedTheme === '1') Dark.set(true)
else if (savedTheme === '0') Dark.set(false)

app.use(createPinia())
app.use(router)
app.mount('#app')
