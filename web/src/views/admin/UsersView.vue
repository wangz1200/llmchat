<script setup>
import { computed, reactive, ref, watch } from 'vue'

import AppIcon from '@/components/AppIcon.vue'
import BaseModal from '@/components/BaseModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import StatCard from '@/components/StatCard.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import UserAvatar from '@/components/UserAvatar.vue'
import { useToast } from '@/composables/useToast'
import {
  createUser,
  deleteUser,
  resetUserPassword,
  ROLE_LABELS,
  ROLE_TONES,
  toggleUserStatus,
  updateUser,
  USER_STATUS_LABELS,
  userStats,
  users,
} from '@/mock/db'
import { formatDateTime, relativeTime } from '@/utils/format'

const toast = useToast()

const keyword = ref('')
const role = ref('all')
const status = ref('all')
const page = ref(1)
const pageSize = ref(10)

const stats = computed(() => userStats())

const filtered = computed(() => {
  const word = keyword.value.trim().toLowerCase()
  return users.filter((item) => {
    if (role.value !== 'all' && item.role !== role.value) return false
    if (status.value !== 'all' && item.status !== status.value) return false
    if (!word) return true
    return [item.user, item.name, item.email].some((field) => String(field).toLowerCase().includes(word))
  })
})

const pageItems = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return filtered.value.slice(start, start + pageSize.value)
})

watch([keyword, role, status], () => {
  page.value = 1
})

watch(pageSize, () => {
  page.value = 1
})

watch(
  () => filtered.value.length,
  () => {
    const max = Math.max(1, Math.ceil(filtered.value.length / pageSize.value))
    if (page.value > max) page.value = max
  }
)

/* ---------------- 新建 / 编辑 ---------------- */

const formOpen = ref(false)
const editing = ref(null)
const saving = ref(false)
const form = reactive({ user: '', name: '', email: '', role: 'viewer', status: 'active', password: '', remark: '' })
const errors = reactive({})

function resetForm() {
  Object.assign(form, { user: '', name: '', email: '', role: 'viewer', status: 'active', password: '', remark: '' })
  Object.keys(errors).forEach((key) => delete errors[key])
}

function openCreate() {
  editing.value = null
  resetForm()
  formOpen.value = true
}

function openEdit(user) {
  editing.value = user
  Object.assign(form, {
    user: user.user,
    name: user.name,
    email: user.email,
    role: user.role,
    status: user.status,
    password: '',
    remark: user.remark,
  })
  Object.keys(errors).forEach((key) => delete errors[key])
  formOpen.value = true
}

function validate() {
  Object.keys(errors).forEach((key) => delete errors[key])
  const user = form.user.trim()
  if (!user) errors.user = '请输入用户名'
  else if (!/^[a-zA-Z0-9_.-]{3,32}$/.test(user)) errors.user = '3–32 位字母、数字或 _ . -'
  else if (users.some((item) => item.user === user && item.id !== editing.value?.id)) errors.user = '该用户名已存在'

  if (!editing.value && form.password && form.password.length < 6) errors.password = '密码至少 6 位'

  return Object.keys(errors).length === 0
}

async function save() {
  if (!validate()) return
  saving.value = true
  try {
    const payload = {
      user: form.user.trim(),
      name: form.name.trim() || form.user.trim(),
      email: form.email.trim(),
      role: form.role,
      status: form.status,
      remark: form.remark.trim(),
    }
    if (editing.value) {
      await updateUser(editing.value.id, payload)
      toast.success('用户信息已更新')
    } else {
      await createUser({ ...payload, password: form.password })
      toast.success('用户创建成功')
    }
    formOpen.value = false
  } catch (error) {
    toast.error(error.message || '保存失败')
  } finally {
    saving.value = false
  }
}

/* ---------------- 其他操作 ---------------- */

const statusLoading = ref(0)
async function toggleStatus(user) {
  statusLoading.value = user.id
  try {
    const updated = await toggleUserStatus(user.id)
    toast.success(updated.status === 'active' ? '账号已启用' : '账号已停用')
  } catch (error) {
    toast.error(error.message || '操作失败')
  } finally {
    statusLoading.value = 0
  }
}

const pwdOpen = ref(false)
const pwdTarget = ref(null)
const pwdLoading = ref(false)
const newPassword = ref('')

async function openResetPassword(user) {
  pwdTarget.value = user
  newPassword.value = ''
  pwdOpen.value = true
  pwdLoading.value = true
  try {
    const result = await resetUserPassword(user.id)
    newPassword.value = result.password
  } catch (error) {
    toast.error(error.message || '重置失败')
  } finally {
    pwdLoading.value = false
  }
}

async function copyPassword() {
  try {
    await navigator.clipboard.writeText(newPassword.value)
    toast.success('初始密码已复制')
  } catch {
    toast.error('复制失败，请手动选择')
  }
}

const deleteTarget = ref(null)
const confirmOpen = ref(false)
const deleting = ref(false)

function openDelete(user) {
  deleteTarget.value = user
  confirmOpen.value = true
}

async function doDelete() {
  if (!deleteTarget.value) return
  deleting.value = true
  try {
    await deleteUser(deleteTarget.value.id)
    toast.success('用户已删除')
    confirmOpen.value = false
  } catch (error) {
    toast.error(error.message || '删除失败')
  } finally {
    deleting.value = false
  }
}

function refresh() {
  toast.info('已刷新用户列表')
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1 class="page-title">用户管理</h1>
        <p class="page-desc">维护平台账号、角色与启停状态，控制谁能访问管理后台与知识库。</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" @click="refresh">
          <AppIcon name="refresh" :size="15" />
          刷新
        </button>
        <button class="btn btn-primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="15" />
          新建用户
        </button>
      </div>
    </div>

    <div class="stat-grid">
      <StatCard label="用户总数" :value="stats.total" unit="人" hint="全部平台账号" icon="users" />
      <StatCard
        label="活跃账号"
        :value="stats.active"
        unit="人"
        :hint="`停用 ${stats.disabled} 人`"
        icon="checkCircle"
        tone="blue"
      />
      <StatCard label="管理员" :value="stats.admins" unit="人" hint="拥有后台全部权限" icon="shield" tone="violet" />
      <StatCard label="本月新增" :value="stats.fresh" unit="人" hint="近 30 天创建" icon="zap" tone="amber" />
    </div>

    <div class="card user-card-wrap">
      <div class="toolbar">
        <div class="input-wrap">
          <AppIcon class="input-icon" name="search" :size="15" />
          <input v-model="keyword" class="input search-input" type="search" placeholder="搜索用户名 / 姓名 / 邮箱" />
        </div>
        <select v-model="role" class="select filter-select" aria-label="按角色筛选">
          <option value="all">全部角色</option>
          <option value="admin">管理员</option>
          <option value="editor">编辑者</option>
          <option value="viewer">访客</option>
        </select>
        <select v-model="status" class="select filter-select" aria-label="按状态筛选">
          <option value="all">全部状态</option>
          <option value="active">正常</option>
          <option value="disabled">已停用</option>
        </select>
        <span class="spacer"></span>
        <span class="toolbar-count">共 {{ filtered.length }} 个用户</span>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>用户</th>
              <th>角色</th>
              <th>状态</th>
              <th class="num">会话数</th>
              <th class="hide-sm">最近登录</th>
              <th class="hide-sm">创建时间</th>
              <th class="col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="user in pageItems" :key="user.id">
              <td>
                <div class="cell-user">
                  <UserAvatar :name="user.name" :size="34" round />
                  <div class="cell-stack">
                    <span class="cell-title">{{ user.name }}</span>
                    <span class="cell-sub">@{{ user.user }}</span>
                  </div>
                </div>
              </td>
              <td>
                <StatusBadge :tone="ROLE_TONES[user.role]" :dot="false">{{ ROLE_LABELS[user.role] }}</StatusBadge>
              </td>
              <td>
                <StatusBadge :tone="user.status === 'active' ? 'green' : 'gray'">
                  {{ USER_STATUS_LABELS[user.status] }}
                </StatusBadge>
              </td>
              <td class="num">{{ user.sessions }}</td>
              <td class="hide-sm">
                <span :title="user.lastLogin ? formatDateTime(user.lastLogin) : '从未登录'">
                  {{ user.lastLogin ? relativeTime(user.lastLogin) : '从未登录' }}
                </span>
              </td>
              <td class="muted hide-sm">{{ formatDateTime(user.createdAt) }}</td>
              <td class="col-actions">
                <div class="row-actions">
                  <button class="icon-btn" type="button" title="编辑" @click="openEdit(user)">
                    <AppIcon name="edit" :size="15" />
                  </button>
                  <button class="icon-btn" type="button" title="重置密码" @click="openResetPassword(user)">
                    <AppIcon name="key" :size="15" />
                  </button>
                  <button
                    class="icon-btn"
                    type="button"
                    :title="user.status === 'active' ? '停用账号' : '启用账号'"
                    :disabled="statusLoading === user.id"
                    @click="toggleStatus(user)"
                  >
                    <AppIcon :name="user.status === 'active' ? 'lock' : 'checkCircle'" :size="15" />
                  </button>
                  <button class="icon-btn danger" type="button" title="删除" @click="openDelete(user)">
                    <AppIcon name="trash" :size="15" />
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!pageItems.length">
              <td colspan="7">
                <EmptyState
                  title="没有找到用户"
                  desc="调整筛选条件，或直接创建一个新账号。"
                  icon="users"
                >
                  <button class="btn btn-ghost btn-sm" type="button" @click="openCreate">新建用户</button>
                </EmptyState>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <PaginationBar
        v-model:page="page"
        v-model:page-size="pageSize"
        :total="filtered.length"
      />
    </div>

    <!-- 新建 / 编辑 -->
    <BaseModal
      v-model:open="formOpen"
      :title="editing ? '编辑用户' : '新建用户'"
      :subtitle="editing ? `正在编辑 @${editing.user}` : '账号创建后可随时调整角色与状态。'"
      width="560px"
    >
      <div class="form-stack">
        <div class="form-grid">
          <div class="field">
            <label class="field-label" for="user-name">用户名<span class="req">*</span></label>
            <input
              id="user-name"
              v-model="form.user"
              class="input"
              :class="{ invalid: errors.user }"
              type="text"
              placeholder="例如 zhangwei"
              autocomplete="off"
            />
            <span v-if="errors.user" class="field-error">{{ errors.user }}</span>
            <span v-else class="field-hint">用于登录，创建后仍可修改。</span>
          </div>
          <div class="field">
            <label class="field-label" for="user-display">显示名</label>
            <input id="user-display" v-model="form.name" class="input" type="text" placeholder="例如 张伟" />
          </div>
        </div>

        <div class="field">
          <label class="field-label" for="user-email">邮箱</label>
          <input id="user-email" v-model="form.email" class="input" type="email" placeholder="name@llmchat.cn" />
        </div>

        <div class="form-grid">
          <div class="field">
            <label class="field-label" for="user-role">角色</label>
            <select id="user-role" v-model="form.role" class="select">
              <option value="admin">管理员 · 全部权限</option>
              <option value="editor">编辑者 · 知识库与任务</option>
              <option value="viewer">访客 · 仅问答</option>
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="user-status">状态</label>
            <select id="user-status" v-model="form.status" class="select">
              <option value="active">正常</option>
              <option value="disabled">停用</option>
            </select>
          </div>
        </div>

        <div v-if="!editing" class="field">
          <label class="field-label" for="user-password">初始密码</label>
          <input
            id="user-password"
            v-model="form.password"
            class="input"
            :class="{ invalid: errors.password }"
            type="text"
            placeholder="留空则由系统生成随机密码"
            autocomplete="new-password"
          />
          <span v-if="errors.password" class="field-error">{{ errors.password }}</span>
        </div>

        <div class="field">
          <label class="field-label" for="user-remark">备注</label>
          <textarea id="user-remark" v-model="form.remark" class="textarea" rows="3" placeholder="部门、职责或账号用途"></textarea>
        </div>
      </div>

      <template #footer="{ close }">
        <button class="btn btn-ghost" type="button" @click="close">取消</button>
        <button class="btn btn-primary" type="button" :disabled="saving" @click="save">
          {{ saving ? '保存中…' : editing ? '保存修改' : '创建用户' }}
        </button>
      </template>
    </BaseModal>

    <!-- 重置密码 -->
    <BaseModal
      v-model:open="pwdOpen"
      title="重置密码"
      :subtitle="`为 @${pwdTarget?.user || ''} 生成新的初始密码，旧密码将立即失效。`"
      width="460px"
    >
      <div class="pwd-panel">
        <div class="pwd-label">初始密码</div>
        <div class="pwd-value">
          <span class="mono">{{ pwdLoading ? '生成中…' : newPassword || '—' }}</span>
          <button class="icon-btn" type="button" :disabled="!newPassword" title="复制" @click="copyPassword">
            <AppIcon name="copy" :size="15" />
          </button>
        </div>
        <p class="field-hint">请通过安全渠道转交给用户，并提醒首次登录后修改密码。</p>
      </div>
      <template #footer="{ close }">
        <button class="btn btn-ghost" type="button" @click="close">关闭</button>
        <button class="btn btn-ghost" type="button" :disabled="pwdLoading" @click="openResetPassword(pwdTarget)">
          <AppIcon name="refresh" :size="14" />
          重新生成
        </button>
      </template>
    </BaseModal>

    <ConfirmDialog
      v-model:open="confirmOpen"
      title="删除用户"
      :message="`确定删除用户「${deleteTarget?.name || ''}」（@${deleteTarget?.user || ''}）吗？该操作不可撤销。`"
      confirm-text="删除"
      :loading="deleting"
      @confirm="doDelete"
    />
  </div>
</template>

<style scoped>
.user-card-wrap {
  margin-top: 16px;
}

.filter-select {
  width: 132px;
  height: 34px;
  font-size: 12.5px;
}

.pwd-panel {
  padding: 14px;
  border: 1px dashed var(--line-strong);
  border-radius: var(--radius);
  background: var(--surface-2);
}

.pwd-label {
  margin-bottom: 6px;
  color: var(--ink-400);
  font-size: 11.5px;
  font-weight: 600;
}

.pwd-value {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 9px;
  background: #fff;
  font-size: 15px;
  letter-spacing: 0.06em;
}

.pwd-value .mono {
  flex: 1;
  letter-spacing: 0.12em;
}

.pwd-panel .field-hint {
  margin-top: 8px;
}

@media (max-width: 760px) {
  .filter-select {
    width: 100%;
  }
}
</style>
