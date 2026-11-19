import Vue from 'vue'
import VueI18n from 'vue-i18n'
import ElementLocale from 'element-ui/lib/locale'
import elementEnLocale from 'element-ui/lib/locale/lang/en'
import elementZhLocale from 'element-ui/lib/locale/lang/zh-CN'

import zhMessages from './zh'
import enMessages from './en'
import pseudoMessages from './pseudo'

Vue.use(VueI18n)

// 获取保存的语言偏好，默认中文（支持环境变量覆盖）
const savedLocale = process.env.VUE_APP_I18N_LOCALE || localStorage.getItem('locale') || 'zh'

const i18n = new VueI18n({
    locale: savedLocale,
    fallbackLocale: 'zh',
    messages: {
        zh: {
            ...zhMessages,
            ...elementZhLocale
        },
        en: {
            ...enMessages,
            ...elementEnLocale
        },
        pseudo: {
            ...pseudoMessages,
            ...elementEnLocale
        }
    }
})

// 集成 Element UI 国际化
ElementLocale.i18n((key, value) => i18n.t(key, value))

export default i18n

// 切换语言的工具函数
export function setLocale(locale) {
    i18n.locale = locale
    localStorage.setItem('locale', locale)
    // 更新文档语言属性
    document.documentElement.lang = locale === 'zh' ? 'zh-CN' : 'en'
}

export function getLocale() {
    return i18n.locale
}
