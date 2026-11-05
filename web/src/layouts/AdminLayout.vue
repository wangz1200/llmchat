<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AppIcon from '@/components/AppIcon.vue'
import UserAvatar from '@/components/UserAvatar.vue'
import { useToast } from '@/composables/useToast'
import { ROLE_LABELS, taskStats } from '@/mock/db'
import { currentUser, logout } from '@/utils/auth'

const route = useRoute()
const router = useRouter()
const toast = useToast()

const user = currentUser()
const roleLabel = ROLE_LABELS[user.role] || '成员'
const stats = computed(() => taskStats())

const mobileOpen = ref(false)
const menuOpen = ref(false)

const nav = computed(() => [
  {
    label: '工作台',
    items: [
      { name: 'chat', label: '智能问答', icon: 'chat', to: '/chat' },
      { name: 'overview', label: '概览', icon: 'grid', to: '/admin/overview' },
    ],
  },
  {
    label: '管理后台',
    items: [
      { name: 'users', label: '用户管理', icon: 'users', to: '/admin/users' },
      { name: 'knowledge', label: '知识管理', icon: 'book', to: '/admin/knowledge' },
      { name: 'reports', label: '报告管理', icon: 'file', to: '/admin/reports' },
      { name: 'tasks', label: '任务管理', icon: 'tasks', to: '/admin/tasks', badge: stats.value.running || '' },
    ],
  },
])

function go(path) {
  mobileOpen.value = false
  router.push(path)
}

function toggleMenu(event) {
  event.stopPropagation()
  menuOpen.value = !menuOpen.value
}

function closeMenu(event) {
  if (event.target.closest('.topbar-user')) return
  menuOpen.value = false
}

function signOut() {
  menuOpen.value = false
  logout()
  toast.info('已退出登录')
  router.push('/login')
}

onMounted(() => document.addEventListener('click', closeMenu))
onBeforeUnmount(() => document.removeEventListener('click', closeMenu))
</script>

<template>
  <div class="shell">
    <aside class="sidebar" :class="{ open: mobileOpen }">
      <div class="brand">
        <div class="brand-mark">成</div>
        <div class="brand-text">
          <div class="brand-name">成果报告AI助手</div>
          <div class="brand-sub">管理与问答平台</div>
        </div>
      </div>

      <nav class="nav">
        <div v-for="group in nav" :key="group.label" class="nav-group">
          <div class="nav-label">{{ group.label }}</div>
          <button
            v-for="item in group.items"
            :key="item.name"
            type="button"
            class="nav-item"
            :class="{ active: route.name === item.name }"
            @click="go(item.to)"
          >
            <AppIcon class="nav-icon" :name="item.icon" :size="17" />
            <span>{{ item.label }}</span>
            <span v-if="item.badge" class="nav-badge">{{ item.badge }}</span>
          </button>
        </div>
      </nav>

      <div class="sidebar-foot">
        <div class="sidebar-meta">
          <span class="live-dot"></span>
          服务运行正常 · v0.1.0
        </div>
        <div class="user-card">
          <UserAvatar :name="user.name" :size="30" round />
          <div class="user-text">
            <div class="user-name">{{ user.name }}</div>
            <div class="user-role">{{ roleLabel }}</div>
          </div>
          <button class="icon-btn sidebar-logout" type="button" title="退出登录" @click="signOut">
            <AppIcon name="logout" :size="15" />
          </button>
        </div>
      </div>
    </aside>

    <div v-if="mobileOpen" class="sidebar-mask" @click="mobileOpen = false"></div>

    <div class="shell-main">
      <header class="topbar">
        <div class="topbar-head">
          <span class="topbar-crumb">
            <span>管理后台</span>
            <AppIcon name="chevronRight" :size="12" />
            <strong>{{ route.meta.title }}</strong>
          </span>
        </div>

        <div class="topbar-actions">
          <button class="icon-btn topbar-menu" type="button" aria-label="打开菜单" @click="mobileOpen = true">
            <AppIcon name="menu" :size="19" />
          </button>
          <button class="btn btn-ghost hide-sm" type="button" @click="router.push('/chat')">
            <AppIcon name="chat" :size="15" />
            返回问答
          </button>
          <button class="icon-btn bell-btn" type="button" title="通知">
            <AppIcon name="bell" :size="18" />
            <span class="bell-dot"></span>
          </button>

          <div class="topbar-user">
            <button class="user-chip" type="button" @click="toggleMenu">
              <UserAvatar :name="user.name" :size="28" round />
              <span class="hide-sm">{{ user.name }}</span>
              <AppIcon name="chevronDown" :size="14" />
            </button>
            <transition name="fade-page">
              <div v-if="menuOpen" class="menu user-menu">
                <div class="user-menu-head">
                  <div class="strong">{{ user.name }}</div>
                  <div class="muted">{{ user.email }}</div>
                </div>
                <div class="menu-sep"></div>
                <button class="menu-item" type="button" @click="toast.info('个人中心暂未开放'); menuOpen = false">
                  <AppIcon name="user" :size="15" />
                  个人资料
                </button>
                <button class="menu-item" type="button" @click="toast.info('设置页开发中'); menuOpen = false">
                  <AppIcon name="settings" :size="15" />
                  偏好设置
                </button>
                <div class="menu-sep"></div>
                <button class="menu-item danger" type="button" @click="signOut">
                  <AppIcon name="logout" :size="15" />
                  退出登录
                </button>
              </div>
            </transition>
          </div>
        </div>
      </header>

      <main class="content">
        <div class="content-inner">
          <router-view />
        </div>
      </main>
    </div>
  </div>
</template>

<style scoped>
.topbar-crumb {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--ink-300);
  font-size: 12px;
  font-weight: 600;
}

.topbar-crumb strong {
  color: var(--ink-900);
  font-size: 14px;
  font-weight: 700;
  letter-spacing: -0.01em;
}

.bell-btn {
  position: relative;
}

.bell-dot {
  position: absolute;
  top: 7px;
  right: 7px;
  width: 6px;
  height: 6px;
  border: 1.5px solid #fff;
  border-radius: 50%;
  background: var(--red-500);
}

.topbar-user {
  position: relative;
}

.user-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 36px;
  padding: 0 9px 0 6px;
  border: 1px solid transparent;
  border-radius: 10px;
  color: var(--ink-700);
  font-size: 12.5px;
  font-weight: 600;
  transition: background 0.16s var(--ease), border-color 0.16s var(--ease);
}

.user-chip:hover {
  border-color: var(--line);
  background: var(--surface-2);
}

.user-menu {
  top: calc(100% + 8px);
  right: 0;
}

.user-menu-head {
  padding: 8px 10px 6px;
  font-size: 12.5px;
}

.sidebar-logout {
  margin-left: auto;
  width: 26px;
  height: 26px;
  color: rgba(255, 255, 255, 0.32);
}

.sidebar-logout:hover:not(:disabled) {
  color: #fff;
  background: rgba(255, 255, 255, 0.1);
}
</style>
