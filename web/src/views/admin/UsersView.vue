<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import AppIcon from '@/components/AppIcon.vue'
import BaseModal from '@/components/BaseModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import UserAvatar from '@/components/UserAvatar.vue'
import { useToast } from '@/composables/useToast'
import { createUser, deleteUser, listUsers, resetUserPassword, updateUser } from '@/api/user'
import { currentUser } from '@/utils/auth'
import { formatDateTime } from '@/utils/format'

const toast = useToast()
const operator = currentUser()
const users = ref([])
const total = ref(0)
const keyword = ref('')
const page = ref(1)
const pageSize = ref(10)
const loading = ref(false)
let requestId = 0

const pageItems = computed(() => users.value)

async function loadUsers() {
  const id = ++requestId
  loading.value = true
  try {
    const data = await listUsers({ keyword: keyword.value.trim(), pageNo: page.value, pageSize: pageSize.value })
    if (id !== requestId) return
    total.value = Number(data?.total || 0)
    const maxPage = Math.max(1, Math.ceil(total.value / pageSize.value))
    if (page.value > maxPage) {
      page.value = maxPage
      return
    }
    users.value = (data?.list || []).map(row => ({
      id: Number(row.user_id),
      user: String(row.user || ''),
      name: String(row.user_name || row.user || ''),
      remark: String(row.user_remark || ''),
      createdAt: Number(row.datetime || 0) * 1000,
    }))
  } catch (error) {
    if (id === requestId) toast.error(`用户列表加载失败：${error.message || '未知错误'}`)
  } finally {
    if (id === requestId) loading.value = false
  }
}

watch([keyword, pageSize], () => {
  if (page.value !== 1) page.value = 1
  else loadUsers()
})
watch(page, loadUsers)
onMounted(loadUsers)
onBeforeUnmount(() => { requestId += 1 })

const formOpen = ref(false)
const editing = ref(null)
const saving = ref(false)
const form = reactive({ user: '', name: '', password: '', remark: '' })
const errors = reactive({})

function openCreate() {
  editing.value = null
  Object.assign(form, { user: '', name: '', password: '', remark: '' })
  Object.keys(errors).forEach(key => delete errors[key])
  formOpen.value = true
}

function openEdit(user) {
  editing.value = user
  Object.assign(form, { user: user.user, name: user.name, password: '', remark: user.remark })
  Object.keys(errors).forEach(key => delete errors[key])
  formOpen.value = true
}

function validate() {
  Object.keys(errors).forEach(key => delete errors[key])
  if (!/^[a-zA-Z0-9_.-]{3,32}$/.test(form.user.trim())) errors.user = '请输入 3–32 位字母、数字或 _ . -'
  if ((!editing.value || form.password) && form.password.length < 6) errors.password = '密码至少 6 位'
  return Object.keys(errors).length === 0
}

async function save() {
  if (saving.value || !validate()) return
  saving.value = true
  try {
    const payload = { user: form.user.trim(), name: form.name.trim() || form.user.trim(), remark: form.remark.trim() }
    if (form.password) payload.password = form.password
    if (editing.value) await updateUser(editing.value.id, payload)
    else await createUser(payload)
    toast.success(editing.value ? '用户信息已更新' : '用户创建成功')
    formOpen.value = false
    await loadUsers()
  } catch (error) {
    toast.error(error.message || '保存失败')
  } finally {
    saving.value = false
  }
}

const pwdOpen = ref(false)
const pwdTarget = ref(null)
const pwdLoading = ref(false)
const newPassword = ref('')
const passwordError = ref('')

function openResetPassword(user) {
  pwdTarget.value = user
  newPassword.value = ''
  passwordError.value = ''
  pwdOpen.value = true
}

async function savePassword() {
  if (pwdLoading.value || !pwdTarget.value) return
  if (newPassword.value.length < 6) {
    passwordError.value = '新密码至少 6 位'
    return
  }
  pwdLoading.value = true
  try {
    await resetUserPassword(pwdTarget.value.id, newPassword.value)
    toast.success('密码已重置')
    pwdOpen.value = false
    newPassword.value = ''
  } catch (error) {
    passwordError.value = error.message || '重置失败'
  } finally {
    pwdLoading.value = false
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
  if (!deleteTarget.value || deleting.value) return
  deleting.value = true
  try {
    await deleteUser(deleteTarget.value.id)
    toast.success('用户已删除')
    confirmOpen.value = false
    await loadUsers()
  } catch (error) {
    toast.error(error.message || '删除失败')
  } finally {
    deleting.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1 class="page-title">用户管理</h1>
        <p class="page-desc">管理平台账号、显示名、密码和备注。</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" :disabled="loading" @click="loadUsers">
          <AppIcon name="refresh" :size="15" />刷新
        </button>
        <button class="btn btn-primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="15" />新建用户
        </button>
      </div>
    </div>

    <div class="card user-card-wrap">
      <div class="toolbar">
        <div class="input-wrap">
          <AppIcon class="input-icon" name="search" :size="15" />
          <input v-model="keyword" class="input search-input" type="search" placeholder="搜索用户名 / 姓名 / 备注" />
        </div>
        <span class="spacer"></span>
        <span class="toolbar-count">共 {{ total }} 个用户</span>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>用户</th><th>备注</th><th class="hide-sm">创建时间</th><th class="col-actions">操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="user in pageItems" :key="user.id">
              <td>
                <div class="cell-user">
                  <UserAvatar :name="user.name" :size="34" round />
                  <div class="cell-stack"><span class="cell-title">{{ user.name }}</span><span class="cell-sub">@{{ user.user }}</span></div>
                </div>
              </td>
              <td>{{ user.remark || '—' }}</td>
              <td class="muted hide-sm">{{ formatDateTime(user.createdAt) }}</td>
              <td class="col-actions">
                <div class="row-actions">
                  <button class="icon-btn" type="button" title="编辑" @click="openEdit(user)"><AppIcon name="edit" :size="15" /></button>
                  <button class="icon-btn" type="button" title="重置密码" @click="openResetPassword(user)"><AppIcon name="key" :size="15" /></button>
                  <button class="icon-btn danger" type="button" title="删除" :disabled="user.id === Number(operator.user_id)" @click="openDelete(user)"><AppIcon name="trash" :size="15" /></button>
                </div>
              </td>
            </tr>
            <tr v-if="!pageItems.length"><td colspan="4"><EmptyState :title="loading ? '正在加载用户…' : '没有找到用户'" desc="调整搜索条件，或创建一个新账号。" icon="users" /></td></tr>
          </tbody>
        </table>
      </div>
      <PaginationBar v-model:page="page" v-model:page-size="pageSize" :total="total" />
    </div>

    <BaseModal v-model:open="formOpen" :title="editing ? '编辑用户' : '新建用户'" :subtitle="editing ? `正在编辑 @${editing.user}` : '填写登录账号和初始密码。'" width="560px">
      <div class="form-stack">
        <div class="form-grid">
          <div class="field">
            <label class="field-label" for="user-name">用户名<span class="req">*</span></label>
            <input id="user-name" v-model="form.user" class="input" :class="{ invalid: errors.user }" autocomplete="off" placeholder="例如 zhangwei" />
            <span v-if="errors.user" class="field-error">{{ errors.user }}</span>
          </div>
          <div class="field"><label class="field-label" for="user-display">显示名</label><input id="user-display" v-model="form.name" class="input" placeholder="例如 张伟" /></div>
        </div>
        <div class="field">
          <label class="field-label" for="user-password">{{ editing ? '新密码（留空保持原密码）' : '初始密码' }}</label>
          <input id="user-password" v-model="form.password" class="input" :class="{ invalid: errors.password }" type="password" placeholder="至少 6 位" autocomplete="new-password" />
          <span v-if="errors.password" class="field-error">{{ errors.password }}</span>
        </div>
        <div class="field"><label class="field-label" for="user-remark">备注</label><textarea id="user-remark" v-model="form.remark" class="textarea" rows="3" placeholder="部门、职责或账号用途"></textarea></div>
      </div>
      <template #footer="{ close }">
        <button class="btn btn-ghost" type="button" :disabled="saving" @click="close">取消</button>
        <button class="btn btn-primary" type="button" :disabled="saving" @click="save">{{ saving ? '保存中…' : editing ? '保存修改' : '创建用户' }}</button>
      </template>
    </BaseModal>

    <BaseModal v-model:open="pwdOpen" title="重置密码" :subtitle="`为 @${pwdTarget?.user || ''} 设置新密码。`" width="460px">
      <div class="field">
        <label class="field-label" for="reset-password">新密码</label>
        <input id="reset-password" v-model="newPassword" class="input" type="password" placeholder="至少 6 位" autocomplete="new-password" />
        <span v-if="passwordError" class="field-error">{{ passwordError }}</span>
      </div>
      <template #footer="{ close }">
        <button class="btn btn-ghost" type="button" :disabled="pwdLoading" @click="close">取消</button>
        <button class="btn btn-primary" type="button" :disabled="pwdLoading" @click="savePassword">{{ pwdLoading ? '保存中…' : '确认重置' }}</button>
      </template>
    </BaseModal>

    <ConfirmDialog v-model:open="confirmOpen" title="删除用户" :message="`确定删除用户「${deleteTarget?.name || ''}」（@${deleteTarget?.user || ''}）吗？`" confirm-text="删除" :loading="deleting" @confirm="doDelete" />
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
