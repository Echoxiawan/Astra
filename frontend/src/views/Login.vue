<template>
  <div class="modern-login">
    <!-- 语言切换按钮 -->
    <div class="lang-switch-corner">
      <el-dropdown @command="handleLanguageChange">
        <span class="lang-trigger">
          <i class="el-icon-s-flag"></i>
          <span>{{ currentLocale === 'zh' ? $t('language.chinese') : $t('language.english') }}</span>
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
    </div>
    
    <div class="login-bg-animation">
      <div class="shape shape-1"></div>
      <div class="shape shape-2"></div>
      <div class="shape shape-3"></div>
    </div>
    
    <div class="login-content">
      <div class="brand-section">
        <div class="logo-box">
          <img :src="logoMarkUrl" class="brand-logo-mark" alt="Astra" />
        </div>
        <div class="brand-text">
          <h1>{{ $t('login.title') }}</h1>
          <p>{{ $t('login.subtitle') }}</p>
        </div>
      </div>

      <div class="login-card-wrapper">
        <div class="glass-card">
          <div class="card-header">
            <h2>{{ $t('login.cardTitle') }}</h2>
            <p>{{ $t('login.cardSubtitle') }}</p>
          </div>
          
          <el-alert
            v-if="errorMessage"
            :title="errorMessage"
            type="error"
            show-icon
            :closable="true"
            @close="errorMessage = ''"
            class="login-alert"
          />
          
          <el-form
            ref="loginForm"
            :model="loginForm"
            :rules="loginRules"
            class="login-form"
            @submit.native.prevent="handleLogin"
          >
            <el-form-item prop="username">
              <el-input
                v-model="loginForm.username"
                :placeholder="$t('login.username')"
                prefix-icon="el-icon-user"
                class="modern-input"
                :disabled="loading"
                @focus="errorMessage = ''"
              />
            </el-form-item>
            
            <el-form-item prop="password">
              <el-input
                v-model="loginForm.password"
                type="password"
                :placeholder="$t('login.password')"
                prefix-icon="el-icon-lock"
                class="modern-input"
                show-password
                :disabled="loading"
                @focus="errorMessage = ''"
                @keyup.enter.native="handleLogin"
              />
            </el-form-item>
            
            <el-form-item>
              <el-button
                type="primary"
                :loading="loading"
                class="login-button"
                @click="handleLogin"
              >
                {{ loading ? $t('login.loggingIn') : $t('login.loginButton') }}
                <i class="el-icon-right" v-if="!loading"></i>
              </el-button>
            </el-form-item>
          </el-form>
        </div>
      </div>
      
      <div class="footer-copyright">
        <p>{{ $t('login.copyright') }}</p>
      </div>
    </div>
  </div>
</template>

<script>
import { loginWithEncrypt } from '@/api/auth'
import { setLocale, getLocale } from '@/i18n'

export default {
  name: 'Login',
  computed: {
    logoMarkUrl() {
      return `${process.env.BASE_URL}logo-mark.svg`
    }
  },
  data() {
    return {
      currentLocale: getLocale(),
      loginForm: {
        username: '',
        password: ''
      },
      loginRules: {
        username: [
          { required: true, message: this.$t('login.usernameRequired'), trigger: 'blur' },
          { min: 2, max: 50, message: this.$t('login.usernameLength'), trigger: 'blur' }
        ],
        password: [
          { required: true, message: this.$t('login.passwordRequired'), trigger: 'blur' },
          { min: 1, max: 100, message: this.$t('login.passwordLength'), trigger: 'blur' }
        ]
      },
      loading: false,
      errorMessage: ''
    }
  },
  methods: {
    handleLanguageChange(lang) {
      setLocale(lang)
      this.currentLocale = lang
    },
    handleLogin() {
      this.errorMessage = ''
      
      this.$refs.loginForm.validate(async (valid) => {
        if (!valid) {
          return
        }
        
        this.loading = true
        try {
          // 使用加密登录
          const res = await loginWithEncrypt(this.loginForm.username, this.loginForm.password)
          
          // 保存 Token 和用户信息到 localStorage
          localStorage.setItem('token', res.access_token)
          localStorage.setItem('username', res.username)
          localStorage.setItem('tokenExpires', Date.now() + res.expires_in * 1000)
          
          this.$message({
            message: this.$t('login.welcome', { name: res.username }),
            type: 'success',
            duration: 2000
          })
          
          // 跳转到首页或之前的页面
          const redirect = this.$route.query.redirect || '/devices'
          this.$router.push(redirect)
        } catch (error) {
          console.error('登录失败:', error)
          // 显示具体的错误信息
          if (error.response && error.response.data) {
            this.errorMessage = error.response.data.detail || this.$t('login.loginFailed')
          } else if (error.message) {
            this.errorMessage = error.message
          } else {
            this.errorMessage = this.$t('login.networkError')
          }
        } finally {
          this.loading = false
        }
      })
    }
  }
}
</script>

<style lang="scss" scoped>
.modern-login {
  min-height: 100vh;
  position: relative;
  overflow: hidden;
  background: #f0f2f5;
  display: flex;
  align-items: center;
  justify-content: center;
}

.lang-switch-corner {
  position: absolute;
  top: 20px;
  right: 20px;
  z-index: 100;
  
  .lang-trigger {
    display: flex;
    align-items: center;
    cursor: pointer;
    padding: 8px 12px;
    border-radius: 6px;
    font-size: 13px;
    color: #606266;
    background: rgba(255, 255, 255, 0.8);
    backdrop-filter: blur(10px);
    transition: all 0.2s;
    
    &:hover {
      background: rgba(255, 255, 255, 0.95);
      box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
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

.el-dropdown-menu__item.active {
  color: #1f8a70;
  background-color: #e8f5f1;
}

.login-bg-animation {
  position: absolute;
  width: 100%;
  height: 100%;
  top: 0;
  left: 0;
  overflow: hidden;
  z-index: 0;
  background: linear-gradient(135deg, #f7f4ee 0%, #d9e5df 100%);
  
  .shape {
    position: absolute;
    border-radius: 50%;
    filter: blur(80px);
    opacity: 0.6;
    animation: float 20s infinite;
  }
  
  .shape-1 {
    width: 600px;
    height: 600px;
    background: #bfe3d6;
    top: -200px;
    left: -200px;
    animation-delay: 0s;
  }
  
  .shape-2 {
    width: 500px;
    height: 500px;
    background: #e8d7b2;
    bottom: -100px;
    right: -100px;
    animation-delay: -5s;
  }
  
  .shape-3 {
    width: 300px;
    height: 300px;
    background: #a6d8c6;
    top: 40%;
    left: 40%;
    animation-delay: -10s;
  }
}

@keyframes float {
  0% { transform: translate(0, 0) rotate(0deg); }
  33% { transform: translate(30px, -50px) rotate(10deg); }
  66% { transform: translate(-20px, 20px) rotate(-5deg); }
  100% { transform: translate(0, 0) rotate(0deg); }
}

.login-content {
  position: relative;
  z-index: 1;
  width: 100%;
  max-width: 440px;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 40px;
}

.brand-section {
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
  
  .logo-box {
    width: 76px;
    height: 76px;
    background: rgba(255, 255, 255, 0.78);
    border: 1px solid rgba(255, 255, 255, 0.92);
    border-radius: 22px;
    display: flex;
    align-items: center;
    justify-content: center;
    box-shadow: 0 14px 30px rgba(31, 138, 112, 0.18);
    
    .brand-logo-mark {
      width: 54px;
      height: 54px;
    }
  }
  
  .brand-text {
    h1 {
      font-size: 28px;
      font-weight: 700;
      color: #303133;
      margin: 0 0 8px 0;
      letter-spacing: -0.5px;
    }
    p {
      color: #606266;
      font-size: 16px;
      margin: 0;
      opacity: 0.8;
    }
  }
}

.glass-card {
  background: rgba(255, 255, 255, 0.7);
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
  border-radius: 20px;
  border: 1px solid rgba(255, 255, 255, 0.6);
  padding: 40px;
  box-shadow: 0 10px 40px rgba(0, 0, 0, 0.05);
  
  .card-header {
    margin-bottom: 30px;
    h2 {
      font-size: 20px;
      font-weight: 600;
      color: #303133;
      margin: 0 0 8px 0;
    }
    p {
      font-size: 14px;
      color: #909399;
      margin: 0;
    }
  }
}

.login-form {
  .el-form-item {
    margin-bottom: 24px;
  }
}

.modern-input {
  ::v-deep .el-input__inner {
    height: 48px;
    line-height: 48px;
    border-radius: 10px;
    border: 1px solid #dcdfe6;
    background: rgba(255, 255, 255, 0.8);
    padding-left: 42px;
    transition: all 0.3s;
    
    &:focus {
      border-color: #1f8a70;
      box-shadow: 0 0 0 3px rgba(31, 138, 112, 0.14);
      background: #fff;
    }
  }
  
  ::v-deep .el-input__prefix {
    left: 10px;
    i { 
      font-size: 18px; 
      line-height: 48px;
      color: #909399;
    }
  }
}

.login-button {
  width: 100%;
  height: 48px;
  font-size: 16px;
  font-weight: 500;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  transition: all 0.3s;
  background: linear-gradient(135deg, #1f8a70 0%, #2aa584 100%);
  border-color: #1f8a70;
  box-shadow: 0 8px 16px rgba(31, 138, 112, 0.22);
  
  &:hover {
    transform: translateY(-1px);
    box-shadow: 0 8px 16px rgba(31, 138, 112, 0.25);
  }
  &:active {
    transform: translateY(0);
  }
}

.login-alert {
  margin-bottom: 20px;
  border-radius: 8px;
}

.footer-copyright {
  text-align: center;
  p {
    font-size: 13px;
    color: #909399;
    margin: 0;
  }
}
</style>
