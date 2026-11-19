import Vue from 'vue'
import ElementUI from 'element-ui'
import 'element-ui/lib/theme-chalk/index.css'
import App from './App.vue'
import router from './router'
import i18n from './i18n'
import './styles/global.scss'
import './styles/modern-ui.scss'

Vue.use(ElementUI, { size: 'medium' })

Vue.config.productionTip = false

if (process.env.NODE_ENV !== 'production' && process.env.VUE_APP_I18N_CHECK === 'true') {
  const { startI18nUiCheck } = require('./utils/i18nUiCheck')
  startI18nUiCheck()
}

new Vue({
  router,
  i18n,
  render: h => h(App)
}).$mount('#app')
