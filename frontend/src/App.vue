<template>
  <div id="app">
    <!-- 登录页面不显示侧边栏 -->
    <template v-if="isLoginPage">
      <router-view />
    </template>

    <!-- 其他页面显示完整布局 -->
    <template v-else>
      <el-container>
        <el-aside width="220px">
          <div class="logo">
            <img :src="logoMarkUrl" class="logo-mark" alt="Astra" />
            <h2>{{ $t('nav.platformName') }}</h2>
          </div>
          <el-menu
            :default-active="activeMenu"
            router
            background-color="#1f2a3a"
            text-color="#bfcbd9"
            active-text-color="#2a9d8f"
          >
            <el-submenu index="device-center">
              <template slot="title">
                <i class="el-icon-mobile-phone"></i>
                <span>{{ $t('nav.deviceCenter') }}</span>
              </template>
              <el-menu-item index="/devices">{{ $t('nav.deviceList') }}</el-menu-item>
              <el-menu-item index="/device-groups">{{ $t('nav.deviceGroups') }}</el-menu-item>
              <el-menu-item index="/device-tags">{{ $t('nav.deviceTags') }}</el-menu-item>
              <el-menu-item index="/appium-servers">{{ $t('nav.appiumServers') }}</el-menu-item>
            </el-submenu>
            <el-submenu index="app-center">
              <template slot="title">
                <i class="el-icon-s-platform"></i>
                <span>{{ $t('nav.appCenter') }}</span>
              </template>
              <el-menu-item index="/apps">{{ $t('nav.appManage') }}</el-menu-item>
              <el-menu-item index="/modules">{{ $t('nav.modules') }}</el-menu-item>
            </el-submenu>
            <el-submenu index="test-center">
              <template slot="title">
                <i class="el-icon-collection"></i>
                <span>{{ $t('nav.testCenter') }}</span>
              </template>
              <el-menu-item index="/test-cases">{{ $t('nav.testCases') }}</el-menu-item>
              <el-menu-item index="/test-suites">{{ $t('nav.testSuites') }}</el-menu-item>
              <el-menu-item index="/test-plans">{{ $t('nav.testPlans') }}</el-menu-item>
            </el-submenu>
            <el-submenu index="exec-report">
              <template slot="title">
                <i class="el-icon-data-analysis"></i>
                <span>{{ $t('nav.execReport') }}</span>
              </template>
              <el-menu-item index="/plan-executions">{{ $t('nav.planExecutions') }}</el-menu-item>
              <el-menu-item index="/executions">{{ $t('nav.singleExecutions') }}</el-menu-item>
              <el-menu-item index="/reports">{{ $t('nav.reports') }}</el-menu-item>
            </el-submenu>
            <el-submenu index="system-settings">
              <template slot="title">
                <i class="el-icon-setting"></i>
                <span>{{ $t('nav.systemSettings') }}</span>
              </template>
              <el-menu-item index="/monitor">
                <i class="el-icon-monitor"></i> {{ $t('nav.workerMonitor') }}
              </el-menu-item>
              <el-menu-item index="/settings">{{ $t('pageTitle.settings') }}</el-menu-item>
              <el-menu-item index="/operation-logs">{{ $t('nav.operationLogs') }}</el-menu-item>
            </el-submenu>
          </el-menu>
        </el-aside>

        <el-container>
          <!-- 顶部导航栏 -->
          <el-header class="app-header">
            <div class="header-left">
              <el-breadcrumb separator="/">
                <el-breadcrumb-item>{{ currentPageTitle }}</el-breadcrumb-item>
              </el-breadcrumb>
            </div>
            <div class="header-right">
              <!-- GitHub 仓库入口 -->
              <a
                href="https://github.com/Echoxiawan/Astra"
                target="_blank"
                rel="noopener noreferrer"
                class="github-header-btn"
                title="GitHub: Echoxiawan/Astra"
              >
                <svg class="github-icon" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
                  <path fill="currentColor" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/>
                </svg>
                <span>GitHub</span>
              </a>

              <!-- 语言切换 -->
              <el-dropdown @command="handleLanguageChange" class="lang-dropdown">
                <span class="lang-trigger">
                  <i class="el-icon-s-flag"></i>
                  <span>{{ currentLanguageLabel }}</span>
                  <i class="el-icon-arrow-down"></i>
                </span>
                <el-dropdown-menu slot="dropdown">
                  <el-dropdown-item command="zh" :class="{ active: currentLocale === 'zh' }">
                    🇨🇳 {{ $t('language.chinese') }}
                  </el-dropdown-item>
                  <el-dropdown-item command="en" :class="{ active: currentLocale === 'en' }">
                    🇺🇸 {{ $t('language.english') }}
                  </el-dropdown-item>
                </el-dropdown-menu>
              </el-dropdown>

              <!-- 用户菜单 -->
              <el-dropdown @command="handleUserCommand">
                <span class="user-dropdown">
                  <i class="el-icon-user-solid"></i>
                  <span class="username">{{ username }}</span>
                  <i class="el-icon-arrow-down"></i>
                </span>
                <el-dropdown-menu slot="dropdown">
                  <el-dropdown-item command="profile" disabled>
                    <i class="el-icon-user"></i> {{ $t('nav.userProfile') }}
                  </el-dropdown-item>
                  <el-dropdown-item divided command="logout">
                    <i class="el-icon-switch-button"></i> {{ $t('nav.logout') }}
                  </el-dropdown-item>
                </el-dropdown-menu>
              </el-dropdown>
            </div>
          </el-header>

          <!-- 多页签栏 -->
          <div class="tab-bar" @contextmenu.prevent>
            <div class="tab-scroll-wrap">
              <div
                v-for="tab in openedTabs"
                :key="tab.key"
                class="tab-item"
                :class="{ 'is-active': tab.key === activeTabKey }"
                @click="switchTab(tab)"
                @contextmenu.prevent="openContextMenu($event, tab)"
              >
                <span class="tab-title" :title="tab.title">{{ tab.title }}</span>
                <i
                  v-if="openedTabs.length > 1"
                  class="el-icon-close tab-close-btn"
                  @click.stop="closeTab(tab)"
                ></i>
              </div>
            </div>

            <!-- 右键菜单 -->
            <div
              v-show="contextMenu.visible"
              class="tab-context-menu"
              :style="{ top: contextMenu.y + 'px', left: contextMenu.x + 'px' }"
              @mouseleave="hideContextMenu"
            >
              <div class="ctx-item" @click="refreshTab(contextMenu.tab)">
                <i class="el-icon-refresh"></i> {{ $t('tabs.refresh') }}
              </div>
              <div class="ctx-item" @click="closeOtherTabs">
                <i class="el-icon-minus"></i> {{ $t('tabs.closeOthers') }}
              </div>
              <div class="ctx-item" @click="closeRightTabs">
                <i class="el-icon-right"></i> {{ $t('tabs.closeRight') }}
              </div>
              <div class="ctx-item ctx-item--danger" @click="closeTab(contextMenu.tab)">
                <i class="el-icon-close"></i> {{ $t('tabs.closeCurrent') }}
              </div>
            </div>
          </div>

          <!-- 内容区 keep-alive 缓存 -->
          <el-main>
            <keep-alive ref="pageKeepAlive" :include="cachedViews">
              <router-view :key="$route.fullPath" />
            </keep-alive>
          </el-main>

          <el-footer class="app-footer">
            {{ $t('login.copyright') }}
          </el-footer>
        </el-container>
      </el-container>
    </template>

    <!-- 右键菜单遮罩层（点击空白关闭） -->
    <div
      v-if="contextMenu.visible"
      class="ctx-mask"
      @click="hideContextMenu"
    ></div>
  </div>
</template>

<script>
import { logout } from '@/api/auth'
import { setLocale, getLocale } from '@/i18n'

export default {
  name: 'App',
  data() {
    return {
      currentUsername: localStorage.getItem('username') || this.$t('nav.notLoggedIn'),
      currentLocale: getLocale(),
      // 已打开的 Tab 列表，每项: { key, path, title, componentName }
      openedTabs: [],
      // 当前激活 Tab 的 key
      activeTabKey: '',
      // 右键菜单状态
      contextMenu: {
        visible: false,
        x: 0,
        y: 0,
        tab: null
      }
    }
  },
  computed: {
    logoMarkUrl() {
      return `${process.env.BASE_URL}logo-mark.svg`
    },
    activeMenu() {
      const path = this.$route.path
      if (path.startsWith('/executions/')) return '/executions'
      if (path.startsWith('/reports')) return '/reports'
      if (path === '/test-cases/new') return '/test-cases'
      if (path.startsWith('/test-cases/') && path.includes('/edit')) return '/test-cases'
      return path
    },
    isLoginPage() {
      return this.$route.path === '/login'
    },
    username() {
      return this.currentUsername
    },
    currentLanguageLabel() {
      return this.currentLocale === 'zh' ? this.$t('language.chinese') : this.$t('language.english')
    },
    // 需要被 keep-alive 缓存的组件名列表
    cachedViews() {
      return [...new Set(
        this.openedTabs
          .filter(tab => tab.keepAlive && tab.componentName)
          .map(tab => tab.componentName)
      )]
    },
    currentPageTitle() {
      return this.getRouteTitle(this.$route)
    }
  },
  watch: {
    '$route'(to, from) {
      // 登录后刷新用户名
      if (from.path === '/login' && to.path !== '/login') {
        this.refreshUsername()
      }
      // 非登录页才处理 tab
      if (to.path !== '/login') {
        this.addTab(to)
      }
      // 刷新 tab：路由回到目标页后，恢复 keepAlive
      if (this._refreshingTabKey && to.fullPath === this._refreshingTabKey) {
        const key = this._refreshingTabKey
        this._refreshingTabKey = null
        const idx = this.openedTabs.findIndex(t => t.key === key)
        if (idx !== -1) {
          this.$set(this.openedTabs, idx, { ...this.openedTabs[idx], keepAlive: true })
        }
      }
    }
  },
  created() {
    this.refreshUsername()
    document.documentElement.lang = this.currentLocale === 'zh' ? 'zh-CN' : 'en'
    // 初始化：将当前路由加入 Tab
    if (!this.isLoginPage) {
      this.addTab(this.$route)
    }
  },
  mounted() {
    // 全局点击关闭右键菜单
    document.addEventListener('click', this.hideContextMenu)
  },
  beforeDestroy() {
    document.removeEventListener('click', this.hideContextMenu)
  },
  methods: {
    // ─── Tab 管理 ───────────────────────────────────────
    /**
     * 将路由加入 Tab 列表（已存在则只激活，不存在则新增）
     */
    addTab(route) {
      const meta = route.meta || {}
      // 没有 title 说明是重定向中间路由（如 "/"），不生成 Tab
      if (!meta.titleKey && !meta.title) return

      const key = route.fullPath
      const title = this.getRouteTitle(route)
      const componentName = meta.componentName || ''
      const keepAlive = meta.keepAlive !== false

      const exists = this.openedTabs.find(t => t.key === key)
      if (!exists) {
        this.openedTabs.push({ key, path: route.fullPath, title, componentName, keepAlive })
      }
      this.activeTabKey = key
    },

    /**
     * 根据路由生成页签标题，详情类页面补充 ID 方便区分多个打开页。
     */
    getRouteTitle(route) {
      const meta = route.meta || {}
      let title = meta.titleKey ? this.$t(meta.titleKey) : (meta.title || this.$t('pageTitle.home'))

      if (route.name === 'ExecutionDetail' && route.params && route.params.id) {
        title = `${title} #${route.params.id}`
      } else if (route.name === 'ReportDetail' && route.params && route.params.id) {
        title = `${title} #${route.params.id}`
      } else if (route.path === '/reports' && route.query && route.query.plan_execution_id) {
        title = `${title} #${route.query.plan_execution_id}`
      } else if (route.name === 'TestCaseEdit' && route.params && route.params.id) {
        title = `${title} #${route.params.id}`
      } else if (route.name === 'DraftCaseList' && route.query && route.query.session_id) {
        title = `${title} #${route.query.session_id}`
      }

      return title
    },

    /**
     * 点击 Tab 切换页面
     */
    switchTab(tab) {
      if (tab.key !== this.$route.fullPath) {
        this.navTo(tab.path)
      }
    },

    /**
     * 关闭指定 Tab
     */
    closeTab(tab) {
      this.hideContextMenu()
      if (!tab || this.openedTabs.length <= 1) return
      const idx = this.openedTabs.findIndex(t => t.key === tab.key)
      if (idx === -1) return
      // 如果关闭的是当前激活的 Tab，跳转到相邻 Tab
      if (tab.key === this.activeTabKey) {
        const next = this.openedTabs[idx + 1] || this.openedTabs[idx - 1]
        if (next) {
          this.navTo(next.path)
        }
      }
      this.openedTabs.splice(idx, 1)
      this.pruneTabCache(tab)
    },

    /**
     * 关闭其他所有 Tab（保留当前右键操作的 Tab）
     */
    closeOtherTabs() {
      this.hideContextMenu()
      const keepTab = this.contextMenu.tab
      if (!keepTab) return
      const removedTabs = this.openedTabs.filter(tab => tab.key !== keepTab.key)
      this.openedTabs = [keepTab]
      removedTabs.forEach(tab => this.pruneTabCache(tab))
      if (this.$route.fullPath !== keepTab.path) {
        this.navTo(keepTab.path)
      }
    },

    /**
     * 关闭右侧 Tab
     */
    closeRightTabs() {
      this.hideContextMenu()
      const keepTab = this.contextMenu.tab
      if (!keepTab) return
      const idx = this.openedTabs.findIndex(t => t.key === keepTab.key)
      if (idx === -1) return
      const removed = this.openedTabs.splice(idx + 1)
      removed.forEach(tab => this.pruneTabCache(tab))
      // 如果当前激活的 Tab 在被移除的列表中，跳回 keepTab
      const removedKeys = removed.map(t => t.key)
      if (removedKeys.includes(this.activeTabKey)) {
        this.navTo(keepTab.path)
      }
    },

    /**
     * 主动释放已关闭页签对应的 keep-alive 实例，避免详情页开多后长期驻留。
     */
    pruneTabCache(tab) {
      if (!tab || !tab.keepAlive) return

      this.$nextTick(() => {
        const keepAlive = this.$refs.pageKeepAlive
        if (!keepAlive || !keepAlive.cache || !keepAlive.keys) return

        const cache = keepAlive.cache
        const keys = keepAlive.keys
        const removeCacheEntry = key => {
          const cached = cache[key]
          if (!cached) return
          if (cached.componentInstance && cached.componentInstance.$destroy) {
            cached.componentInstance.$destroy()
          }
          delete cache[key]
          const keyIndex = keys.indexOf(key)
          if (keyIndex > -1) keys.splice(keyIndex, 1)
        }

        if (cache[tab.key]) {
          removeCacheEntry(tab.key)
          return
        }

        Object.keys(cache).forEach(key => {
          const vnode = cache[key]
          const vnodeKey = vnode && vnode.key
          const route = vnode && vnode.componentInstance && vnode.componentInstance.$route
          if (key === tab.key || vnodeKey === tab.key || (route && route.fullPath === tab.key)) {
            removeCacheEntry(key)
          }
        })
      })
    },

    /**
     * 登出时释放所有页面缓存，避免下次登录看到旧状态。
     */
    clearAllPageCache() {
      this.$nextTick(() => {
        const keepAlive = this.$refs.pageKeepAlive
        if (!keepAlive || !keepAlive.cache || !keepAlive.keys) return

        Object.keys(keepAlive.cache).forEach(key => {
          const cached = keepAlive.cache[key]
          if (cached && cached.componentInstance && cached.componentInstance.$destroy) {
            cached.componentInstance.$destroy()
          }
          delete keepAlive.cache[key]
        })
        keepAlive.keys.splice(0, keepAlive.keys.length)
      })
    },

    // ─── 路由导航（统一捕获 NavigationDuplicated）────────────
    navTo(path) {
      this.$router.push(path).catch(err => {
        // 忽略「导航到当前路由」的冗余警告，其余错误正常抛出
        if (err && err.name !== 'NavigationDuplicated') throw err
      })
    },

    // ─── 右键菜单 ────────────────────────────────────────
    openContextMenu(event, tab) {
      // 防止菜单超出屏幕右边界
      const menuWidth = 160
      const x = event.clientX + menuWidth > window.innerWidth
        ? window.innerWidth - menuWidth - 8
        : event.clientX
      this.contextMenu = { visible: true, x, y: event.clientY, tab }
    },
    hideContextMenu() {
      this.contextMenu.visible = false
    },

    /**
     * 刷新指定 Tab（精准刷新，不影响其他页面缓存）
     *
     * 原理：
     *   1. 临时将目标 tab 的 keepAlive 设为 false
     *      → cachedViews（keep-alive :include）不再包含该 componentName
     *      → Vue 会主动销毁该组件的缓存实例
     *   2. 等两个 nextTick 确保 Vue 已完成 DOM 更新（组件实例已销毁）
     *   3. 如果是当前激活页：跳到 /redirect 再跳回，触发组件全新 mount
     *      路由回到目标时，watch.$route 会自动恢复 keepAlive: true
     *   4. 如果是后台 tab：仅清除缓存即可，下次用户切换过去时会重新 mount
     *      等缓存清除后立即恢复 keepAlive: true
     */
    refreshTab(tab) {
      this.hideContextMenu()
      if (!tab) return

      const idx = this.openedTabs.findIndex(t => t.key === tab.key)
      if (idx === -1) return

      const isCurrentTab = tab.key === this.$route.fullPath

      // 步骤1：临时关闭 keepAlive，让 cachedViews 移除该组件名
      this.$set(this.openedTabs, idx, { ...this.openedTabs[idx], keepAlive: false })

      // 步骤2：等 Vue 更新两帧，确保 keep-alive include 已更新、组件缓存已清除
      this.$nextTick(() => {
        this.$nextTick(() => {
          if (isCurrentTab) {
            // 步骤3a：当前页 → 跳到 /redirect 再跳回，组件会全新 mount
            // watch.$route 检测到回到目标路由后会自动恢复 keepAlive
            this._refreshingTabKey = tab.key
            this.$router.replace({
              path: '/redirect',
              query: { to: tab.path }
            }).catch(() => {
              // /redirect 跳转失败时清理标记
              this._refreshingTabKey = null
            })
          } else {
            // 步骤3b：后台 tab → 缓存已清除，立即恢复 keepAlive
            // 用户下次切换到该 tab 时组件会重新 mount
            const currentIdx = this.openedTabs.findIndex(t => t.key === tab.key)
            if (currentIdx !== -1) {
              this.$set(this.openedTabs, currentIdx, { ...this.openedTabs[currentIdx], keepAlive: true })
            }
          }
        })
      })
    },

    // ─── 用户 & 语言 ─────────────────────────────────────
    refreshUsername() {
      this.currentUsername = localStorage.getItem('username') || this.$t('nav.notLoggedIn')
    },
    handleLanguageChange(lang) {
      setLocale(lang)
      this.currentLocale = lang
      this.refreshUsername()
      this.openedTabs = this.openedTabs.map(tab => {
        const resolved = this.$router.resolve(tab.path).route
        return {
          ...tab,
          title: this.getRouteTitle(resolved)
        }
      })
    },
    async handleUserCommand(command) {
      if (command === 'logout') {
        await this.handleLogout()
      }
    },
    async handleLogout() {
      try {
        await logout()
      } catch (error) {
        console.warn('登出 API 调用失败:', error)
      }
      localStorage.removeItem('token')
      localStorage.removeItem('username')
      localStorage.removeItem('tokenExpires')
      this.currentUsername = this.$t('nav.notLoggedIn')
      // 清空 Tab 列表
      this.clearAllPageCache()
      this.openedTabs = []
      this.activeTabKey = ''
      this.$message.success(this.$t('nav.loggedOut'))
      this.navTo('/login')
    }
  }
}
</script>

<style lang="scss">
#app {
  height: 100vh;
}

.el-container {
  height: 100%;
}

// ─── 侧边栏 ────────────────────────────────────────────
.el-aside {
  background: linear-gradient(180deg, #1b2532 0%, #13202c 100%);
  overflow: hidden;
  display: flex;
  flex-direction: column;
  border-right: 1px solid rgba(255, 255, 255, 0.04);

  .logo {
    height: 60px;
    display: flex;
    align-items: center;
    justify-content: center;
    background: rgba(255, 255, 255, 0.05);
    border-bottom: 1px solid rgba(255, 255, 255, 0.05);

    .logo-mark {
      width: 28px;
      height: 28px;
      margin-right: 9px;
      filter: drop-shadow(0 2px 6px rgba(63, 140, 255, 0.28));
    }

    h2 {
      color: #fff;
      font-size: 17px;
      font-weight: 700;
      letter-spacing: 0.2px;
      margin: 0;
    }
  }

  .el-menu {
    border-right: none;
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    overflow-x: auto;
    white-space: nowrap;
    background: transparent;
  }

  .el-menu-item,
  .el-submenu__title {
    color: #b9c2d0;
  }

  .el-menu-item:hover,
  .el-submenu__title:hover {
    background-color: rgba(255, 255, 255, 0.08);
    color: #e9f1f6;
  }

  .el-menu-item.is-active {
    background: rgba(31, 138, 112, 0.22);
    color: #ffffff;
    position: relative;
  }

  .el-menu-item.is-active::before {
    content: '';
    position: absolute;
    left: 0;
    top: 10px;
    bottom: 10px;
    width: 3px;
    background: linear-gradient(180deg, #1f8a70, #5cc3a8);
  }
}

// ─── 顶部 Header ──────────────────────────────────────
.app-header {
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid rgba(231, 225, 216, 0.9);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  height: 56px !important;
  box-shadow: 0 10px 30px rgba(24, 31, 38, 0.05);

  .header-left {
    display: flex;
    align-items: center;
  }

  .header-right {
    display: flex;
    align-items: center;
    gap: 14px;
  }

  .github-header-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 12px;
    border-radius: 999px;
    background: #1f2a3a;
    color: #ffffff;
    font-size: 13px;
    font-weight: 500;
    text-decoration: none;
    line-height: 1;
    transition: background-color 0.2s, transform 0.15s, box-shadow 0.2s;
    box-shadow: 0 2px 8px rgba(31, 42, 58, 0.16);

    &:hover {
      background: #1f8a70;
      color: #ffffff;
      transform: translateY(-1px);
      box-shadow: 0 4px 12px rgba(31, 138, 112, 0.28);
    }

    .github-icon {
      flex-shrink: 0;
    }
  }

  .lang-dropdown {
    .lang-trigger {
      display: flex;
      align-items: center;
      cursor: pointer;
      padding: 6px 10px;
      border-radius: 6px;
      font-size: 13px;
      color: #4f5b6b;
      transition: background-color 0.2s;

      &:hover {
        background-color: #f4f1ec;
      }

      i {
        margin-right: 4px;
      }

      .el-icon-arrow-down {
        margin-left: 4px;
        margin-right: 0;
      }
    }
  }

  .user-dropdown {
    display: flex;
    align-items: center;
    cursor: pointer;
    padding: 8px 12px;
    border-radius: 8px;
    transition: background-color 0.2s;

    &:hover {
      background-color: #f4f1ec;
    }

    .username {
      margin: 0 8px;
      font-size: 14px;
      color: #1b1f24;
    }

    i {
      color: #6b7485;
    }
  }
}

// ─── 多页签栏 ──────────────────────────────────────────
.tab-bar {
  position: relative;
  height: 38px;
  background: #f0ede8;
  border-bottom: 1px solid #ddd9d2;
  display: flex;
  align-items: stretch;
  flex-shrink: 0;
  user-select: none;

  .tab-scroll-wrap {
    display: flex;
    align-items: stretch;
    overflow-x: auto;
    overflow-y: hidden;
    flex: 1;
    // 隐藏滚动条但保留功能
    scrollbar-width: none;
    &::-webkit-scrollbar { display: none; }
  }

  .tab-item {
    display: inline-flex;
    align-items: center;
    padding: 0 14px;
    height: 100%;
    min-width: 90px;
    max-width: 180px;
    font-size: 13px;
    color: #5a6270;
    cursor: pointer;
    border-right: 1px solid #ddd9d2;
    white-space: nowrap;
    transition: background 0.15s, color 0.15s;
    position: relative;
    flex-shrink: 0;

    &:hover {
      background: rgba(42, 157, 143, 0.08);
      color: #2a9d8f;
    }

    &.is-active {
      background: #fff;
      color: #1b2532;
      font-weight: 500;

      // 激活底部指示线
      &::after {
        content: '';
        position: absolute;
        bottom: 0;
        left: 0;
        right: 0;
        height: 2px;
        background: linear-gradient(90deg, #1f8a70, #5cc3a8);
      }
    }

    .tab-title {
      flex: 1;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .tab-close-btn {
      flex-shrink: 0;
      margin-left: 6px;
      font-size: 11px;
      color: #9aa3af;
      border-radius: 3px;
      padding: 2px;
      transition: background 0.15s, color 0.15s;

      &:hover {
        background: rgba(220, 53, 69, 0.12);
        color: #dc3545;
      }
    }
  }

  // ─── 右键菜单 ─────────────────────────────────────────
  .tab-context-menu {
    position: fixed;
    z-index: 9999;
    background: #fff;
    border: 1px solid #e4e0d9;
    border-radius: 8px;
    padding: 4px 0;
    min-width: 160px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);

    .ctx-item {
      padding: 8px 16px;
      font-size: 13px;
      color: #3a4250;
      cursor: pointer;
      display: flex;
      align-items: center;
      gap: 8px;
      transition: background 0.15s;

      &:hover {
        background: #f4f1ec;
      }

      &--danger {
        color: #dc3545;

        &:hover {
          background: rgba(220, 53, 69, 0.08);
        }
      }
    }
  }
}

// 右键菜单遮罩
.ctx-mask {
  position: fixed;
  inset: 0;
  z-index: 9998;
}

// ─── 主内容区 ─────────────────────────────────────────
.el-main {
  background: linear-gradient(180deg, #f8f6f2 0%, #eef1ec 100%);
  padding: 22px;
  padding-bottom: 60px;
  overflow: auto;
  // 减去: 顶栏(56px) + tab栏(38px) + footer(40px)
  height: calc(100vh - 134px);
}

// ─── Footer ───────────────────────────────────────────
.app-footer {
  height: 40px !important;
  line-height: 40px;
  text-align: center;
  background-color: #f4f1ec;
  border-top: 1px solid #e7e1d8;
  color: #7f8a9b;
  font-size: 12px;
  position: fixed;
  bottom: 0;
  left: 220px;
  right: 0;
  z-index: 100;
}

// 语言切换下拉菜单激活状态
.el-dropdown-menu__item.active {
  color: #1f8a70;
  background-color: #e8f5f1;
}
</style>
