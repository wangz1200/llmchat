<script setup>
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AppIcon from '@/components/AppIcon.vue'
import { useToast } from '@/composables/useToast'
import { login as loginApi } from '@/api/auth'
import { saveAuth } from '@/utils/auth'

const router = useRouter()
const route = useRoute()
const toast = useToast()

const form = reactive({ user: 'admin', password: 'admin', remember: true })
const loading = ref(false)
const error = ref('')

const features = [
  { icon: 'chat', title: '流式问答', desc: '基于知识库检索，逐字输出并标注引用来源' },
  { icon: 'book', title: '知识管理', desc: '文档解析、片切分与向量化，全流程可追踪' },
  { icon: 'tasks', title: '任务中心', desc: '解析、同步与报告任务的进度和日志' },
]

function fillDemo() {
  form.user = 'admin'
  form.password = 'admin'
  error.value = ''
}

async function submit() {
  error.value = ''
  if (!form.user.trim()) {
    error.value = '请输入用户名'
    return
  }
  if (!form.password.trim()) {
    error.value = '请输入密码'
    return
  }
  loading.value = true
  try {
    const data = await loginApi(form.user.trim(), form.password)
    saveAuth(data)
    toast.success('登录成功，欢迎回来')
    router.replace(String(route.query.redirect || '/chat'))
  } catch (ex) {
    error.value = ex?.message || '登录失败，请稍后重试'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <section class="login-brand">
      <div class="brand-top">
        <span class="brand-mark">海</span>
        <div>
          <div class="brand-name">海外报告助手</div>
          <div class="brand-sub">智能问答与报告生成平台</div>
        </div>
      </div>

      <div class="brand-body">
        <p class="brand-kicker">知识 · 任务 · 洞察</p>
        <h1>让知识库<br />成为团队的第二大脑</h1>
        <p class="brand-desc">
          把散落的制度、报告与业务文档集中入库，通过检索增强的流式问答快速找到答案，并把解析、同步、报告生成交给任务中心。
        </p>

        <ul class="feature-list">
          <li v-for="item in features" :key="item.title">
            <span class="feature-icon"><AppIcon :name="item.icon" :size="16" /></span>
            <div>
              <strong>{{ item.title }}</strong>
              <p>{{ item.desc }}</p>
            </div>
          </li>
        </ul>
      </div>

      <div class="brand-foot">
        <span>© 2026 海外报告助手</span>
        <span class="mono">版本 0.1.0</span>
      </div>
    </section>

    <section class="login-panel">
      <div class="login-card">
        <div class="login-head">
          <h2>登录控制台</h2>
          <p>使用平台账号登录后进入工作台。</p>
        </div>

        <form class="login-form" @submit.prevent="submit">
          <div class="field">
            <label class="field-label" for="login-user">用户名</label>
            <div class="input-wrap">
              <AppIcon class="input-icon" name="user" :size="15" />
              <input
                id="login-user"
                v-model="form.user"
                class="input login-input"
                type="text"
                placeholder="请输入用户名"
                autocomplete="username"
              />
            </div>
          </div>

          <div class="field">
            <label class="field-label" for="login-password">密码</label>
            <div class="input-wrap">
              <AppIcon class="input-icon" name="lock" :size="15" />
              <input
                id="login-password"
                v-model="form.password"
                class="input login-input"
                type="password"
                placeholder="请输入密码"
                autocomplete="current-password"
              />
            </div>
          </div>

          <div class="login-row">
            <label class="check">
              <input v-model="form.remember" type="checkbox" />
              记住登录状态
            </label>
            <button class="link-btn" type="button" @click="toast.info('请联系管理员重置密码')">忘记密码？</button>
          </div>

          <p v-if="error" class="login-error">{{ error }}</p>

          <button class="btn btn-primary btn-lg btn-block" type="submit" :disabled="loading">
            {{ loading ? '登录中…' : '登录' }}
          </button>
        </form>

        <div class="login-hint">
          <AppIcon name="info" :size="15" />
          <span>默认账号：admin / admin（凭据来自后端用户表）。</span>
          <button class="link-btn" type="button" @click="fillDemo">填入默认账号</button>
        </div>
      </div>

      <p class="login-foot">登录即表示同意《平台使用规范》与《数据安全管理制度》</p>
    </section>
  </div>
</template>

<style scoped>
.login-page {
  display: grid;
  min-height: 100vh;
  grid-template-columns: 1.05fr 1fr;
  background: var(--bg);
}

/* 左侧品牌区 */
.login-brand {
  position: relative;
  display: flex;
  flex-direction: column;
  padding: 38px 46px 28px;
  overflow: hidden;
  color: #fff;
  background: linear-gradient(150deg, #0b2a5b 0%, #1450a8 55%, #1f6fd0 100%);
}

.login-brand::before {
  content: '';
  position: absolute;
  top: -120px;
  right: -80px;
  width: 420px;
  height: 420px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(64, 150, 255, 0.22), transparent 66%);
}

.login-brand::after {
  content: '';
  position: absolute;
  bottom: -160px;
  left: -100px;
  width: 380px;
  height: 380px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(69, 119, 179, 0.16), transparent 68%);
}

.brand-top {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 11px;
}

.brand-mark {
  display: grid;
  width: 38px;
  height: 38px;
  place-items: center;
  border-radius: 12px;
  color: #ffffff;
  background: rgba(255, 255, 255, 0.16);
  border: 1px solid rgba(255, 255, 255, 0.28);
  font-size: 19px;
  font-weight: 800;
}

.brand-name {
  font-size: 16px;
  font-weight: 800;
  letter-spacing: -0.03em;
}

.brand-sub {
  color: rgba(255, 255, 255, 0.44);
  font-size: 10.5px;
  letter-spacing: 0.05em;
}

.brand-body {
  position: relative;
  z-index: 1;
  max-width: 460px;
  margin: auto 0;
  padding: 40px 0;
}

.brand-kicker {
  color: rgba(159, 224, 209, 0.7);
  font-size: 9.5px;
  font-weight: 800;
  letter-spacing: 0.22em;
}

.brand-body h1 {
  margin: 14px 0 16px;
  font-size: 38px;
  font-weight: 800;
  letter-spacing: -0.045em;
  line-height: 1.25;
}

.brand-desc {
  max-width: 420px;
  color: rgba(255, 255, 255, 0.55);
  font-size: 12.5px;
  line-height: 1.9;
}

.feature-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin-top: 34px;
}

.feature-list li {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}

.feature-icon {
  display: grid;
  width: 32px;
  height: 32px;
  flex: none;
  place-items: center;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 10px;
  color: #9fe0d1;
  background: rgba(255, 255, 255, 0.05);
}

.feature-list strong {
  font-size: 12.5px;
}

.feature-list p {
  margin-top: 2px;
  color: rgba(255, 255, 255, 0.44);
  font-size: 11px;
  line-height: 1.7;
}

.brand-foot {
  position: relative;
  z-index: 1;
  display: flex;
  justify-content: space-between;
  color: rgba(255, 255, 255, 0.3);
  font-size: 10px;
}

/* 右侧表单 */
.login-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 40px 32px;
}

.login-card {
  width: min(400px, 100%);
}

.login-head h2 {
  font-size: 25px;
  font-weight: 800;
  letter-spacing: -0.03em;
}

.login-head p {
  margin-top: 7px;
  color: var(--ink-400);
  font-size: 12.5px;
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin-top: 28px;
}

.login-input {
  height: 44px;
  border-radius: 11px;
}

.login-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: -2px;
}

.check {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: var(--ink-500);
  font-size: 12px;
  cursor: pointer;
}

.check input {
  width: 14px;
  height: 14px;
  accent-color: var(--teal-600);
}

.login-error {
  padding: 8px 11px;
  border: 1px solid #f0d5d2;
  border-radius: 9px;
  color: var(--red-600);
  background: #fff8f7;
  font-size: 11.5px;
}

.login-form .btn {
  margin-top: 4px;
}

.login-hint {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 22px;
  padding: 10px 12px;
  border: 1px dashed var(--line-strong);
  border-radius: 10px;
  color: var(--ink-400);
  font-size: 11px;
  line-height: 1.6;
}

.login-hint .link-btn {
  margin-left: auto;
  white-space: nowrap;
}

.login-foot {
  margin-top: 26px;
  color: var(--ink-300);
  font-size: 10.5px;
  text-align: center;
}

@media (max-width: 900px) {
  .login-page {
    grid-template-columns: 1fr;
  }

  .login-brand {
    padding: 26px 24px 30px;
  }

  .brand-body {
    padding: 28px 0 12px;
  }

  .brand-body h1 {
    font-size: 28px;
  }

  .feature-list,
  .brand-foot {
    display: none;
  }

  .login-panel {
    padding: 30px 22px 40px;
  }
}
</style>
