<template>
  <div :class="embedded ? '' : 'page-card'">
    <div v-if="section === 'roles' || (!section && activeTab === 'roles')">
        <a-space style="width: 100%; justify-content: space-between; margin-bottom: 12px">
          <a-input-search v-model:value="roleKeyword" placeholder="搜索角色码/角色名称" style="width: 240px" @search="loadRoles" allow-clear />
          <a-button type="primary" @click="openRoleModal()">＋ 新增角色</a-button>
        </a-space>
        <a-table :dataSource="roles" rowKey="id" size="middle">
          <a-table-column title="唯一识别码" dataIndex="role_code" />
          <a-table-column title="角色名称" dataIndex="role_name" />
          <a-table-column title="数据权限" dataIndex="data_scope">
            <template #default="{ text }"><a-tag color="blue">{{ scopeLabels[text] || text }}</a-tag></template>
          </a-table-column>
          <a-table-column title="已授菜单权限数">
            <template #default="{ record }">{{ record.permission_codes?.length || 0 }} 项</template>
          </a-table-column>
          <a-table-column title="操作" width="180">
            <template #default="{ record }">
              <a-space>
                <a-button size="small" type="link" @click="openRoleModal(record)">权限分配</a-button>
                <a-button v-if="!record.is_system" size="small" danger type="link" @click="deleteRole(record.id)">删除</a-button>
              </a-space>
            </template>
          </a-table-column>
        </a-table>
    </div>

    <div v-if="section === 'users' || (!section && activeTab === 'users')">
        <a-space style="width: 100%; justify-content: space-between; margin-bottom: 12px">
          <a-input-search v-model:value="userKeyword" placeholder="搜索用户名/姓名/手机号" style="width: 240px" @search="loadUsers" allow-clear />
          <a-button type="primary" @click="openUserModal()">＋ 新增人员账号</a-button>
        </a-space>
        <a-table :dataSource="users" rowKey="id" size="middle">
          <a-table-column title="账号 / 姓名">
            <template #default="{ record }"><b>{{ record.real_name }}</b> ({{ record.username }})</template>
          </a-table-column>
          <a-table-column title="手机号" dataIndex="phone" />
          <a-table-column title="所属项目 / 驻点站台">
            <template #default="{ record }">{{ record.project_name || '-' }} / {{ record.station_name || '-' }}</template>
          </a-table-column>
          <a-table-column title="角色" dataIndex="role_name" />
          <a-table-column title="技能标签">
            <template #default="{ record }">
              <a-tag v-for="sk in (record.skills || []).slice(0, 2)" :key="sk" color="cyan" style="margin-bottom: 2px">{{ sk }}</a-tag>
            </template>
          </a-table-column>
          <a-table-column title="启用与在岗状态">
            <template #default="{ record }">
              <a-tag :color="record.is_active ? 'green' : 'red'">{{ record.is_active ? '已启用' : '待审/禁用' }}</a-tag>
              <a-tag :color="record.shift_status === 'on_duty' ? 'blue' : 'orange'">{{ record.shift_status === 'on_duty' ? '在岗' : '请假中' }}</a-tag>
            </template>
          </a-table-column>
          <a-table-column title="操作" width="180">
            <template #default="{ record }">
              <a-space>
                <a-button size="small" type="link" @click="openUserModal(record)">编辑</a-button>
                <a-button v-if="record.approval_status === 'pending' || !record.is_active" size="small" type="primary" @click="approveUser(record)">确认授权</a-button>
              </a-space>
            </template>
          </a-table-column>
        </a-table>
    </div>

    <!-- 角色与树形权限弹窗（默认折叠，展开支持勾选） -->
    <a-modal v-model:open="roleOpen" :title="roleForm.id ? '编辑角色与树形权限分配' : '新增角色'" width="560px" @ok="saveRole">
      <a-form layout="vertical">
        <a-form-item label="唯一识别码"><a-input v-model:value="roleForm.role_code" :disabled="!!roleForm.id" placeholder="ROLE_CUSTOM_01" /></a-form-item>
        <a-form-item label="角色名称"><a-input v-model:value="roleForm.role_name" /></a-form-item>
        <a-form-item label="数据权限级别">
          <a-select v-model:value="roleForm.data_scope">
            <a-select-option value="personal">个人数据</a-select-option>
            <a-select-option value="station">站点数据</a-select-option>
            <a-select-option value="project">项目数据</a-select-option>
            <a-select-option value="platform">平台数据</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="树形权限菜单（默认折叠，展开勾选）">
          <div style="border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px; max-height: 240px; overflow-y: auto">
            <a-tree
              checkable
              :defaultExpandAll="false"
              :tree-data="menuTree"
              v-model:checkedKeys="roleForm.permission_codes"
            />
          </div>
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 用户新增/编辑弹窗（项目->站点联动） -->
    <a-modal v-model:open="userOpen" :title="userForm.id ? '编辑用户' : '新增用户'" width="560px" @ok="saveUser">
      <a-form layout="vertical">
        <a-row :gutter="12">
          <a-col :span="12"><a-form-item label="用户名"><a-input v-model:value="userForm.username" :disabled="!!userForm.id" /></a-form-item></a-col>
          <a-col :span="12"><a-form-item label="姓名"><a-input v-model:value="userForm.real_name" /></a-form-item></a-col>
        </a-row>
        <a-row :gutter="12">
          <a-col :span="12"><a-form-item label="手机号"><a-input v-model:value="userForm.phone" /></a-form-item></a-col>
          <a-col :span="12">
            <a-form-item label="角色">
              <a-select v-model:value="userForm.role_id">
                <a-select-option v-for="r in roles" :key="r.id" :value="r.id">{{ r.role_name }}</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="12">
          <a-col :span="12">
            <a-form-item label="所属项目">
              <a-select v-model:value="userForm.project_id" @change="userForm.station_id = undefined">
                <a-select-option v-for="p in projects" :key="p.id" :value="p.id">{{ p.project_name }}</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="所属站点（联动项目）">
              <a-select v-model:value="userForm.station_id">
                <a-select-option v-for="s in linkedStations" :key="s.id" :value="s.id">{{ s.station_name }}</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="启用状态"><a-switch v-model:checked="userForm.is_active" /></a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { message } from 'ant-design-vue'
import api from '../api/client'

const props = defineProps<{ embedded?: boolean; section?: 'roles' | 'users' }>()

const route = useRoute()
const activeTab = ref(String(route.query.tab || 'roles'))
watch(() => route.query.tab, (val) => {
  if (val && !props.section) activeTab.value = String(val)
})
const roleKeyword = ref('')
const userKeyword = ref('')
const roles = ref<any[]>([])
const users = ref<any[]>([])
const projects = ref<any[]>([])
const stations = ref<any[]>([])
const menuTree = ref<any[]>([])
const scopeLabels: Record<string, string> = { personal: '个人数据', station: '站点数据', project: '项目数据', platform: '平台数据' }

const roleOpen = ref(false)
const roleForm = reactive({ id: '', role_code: '', role_name: '', data_scope: 'station', permission_codes: [] as string[] })

const userOpen = ref(false)
const userForm = reactive({ id: '', username: '', real_name: '', phone: '', project_id: undefined as string | undefined, station_id: undefined as string | undefined, role_id: undefined as string | undefined, is_active: true })
const linkedStations = computed(() => userForm.project_id ? stations.value.filter((s) => s.project_id === userForm.project_id) : stations.value)

async function loadRoles() {
  const { data } = await api.get('/admin/roles', { params: { keyword: roleKeyword.value || undefined } })
  roles.value = data.items || []
}
async function loadUsers() {
  const { data } = await api.get('/admin/users', { params: { keyword: userKeyword.value || undefined } })
  users.value = data.items || []
}
function openRoleModal(r?: any) {
  Object.assign(roleForm, r ? { id: r.id, role_code: r.role_code, role_name: r.role_name, data_scope: r.data_scope, permission_codes: [...(r.permission_codes || [])] } : { id: '', role_code: '', role_name: '', data_scope: 'station', permission_codes: [] })
  roleOpen.value = true
}
async function saveRole() {
  const perms = Array.isArray(roleForm.permission_codes) ? roleForm.permission_codes : (roleForm.permission_codes as any).checked || []
  if (roleForm.id) {
    await api.put(`/admin/roles/${roleForm.id}`, { role_name: roleForm.role_name, data_scope: roleForm.data_scope, permission_codes: perms })
  } else {
    await api.post('/admin/roles', { role_code: roleForm.role_code, role_name: roleForm.role_name, data_scope: roleForm.data_scope, permission_codes: perms })
  }
  message.success('角色保存成功')
  roleOpen.value = false
  loadRoles()
}
async function deleteRole(id: string) {
  await api.delete(`/admin/roles/${id}`)
  message.success('角色已删除')
  loadRoles()
}
function openUserModal(u?: any) {
  Object.assign(userForm, u ? { id: u.id, username: u.username, real_name: u.real_name, phone: u.phone, project_id: u.project_id, station_id: u.station_id, role_id: u.role_id, is_active: u.is_active } : { id: '', username: '', real_name: '', phone: '', project_id: projects.value[0]?.id, station_id: undefined, role_id: roles.value[0]?.id, is_active: true })
  userOpen.value = true
}
async function saveUser() {
  if (userForm.id) {
    await api.put(`/admin/users/${userForm.id}`, userForm)
  } else {
    await api.post('/admin/users', userForm)
  }
  message.success('用户保存成功')
  userOpen.value = false
  loadUsers()
}
async function approveUser(u: any) {
  await api.put(`/admin/users/${u.id}`, { is_active: true, approval_status: 'approved' })
  message.success(`已确认授权用户 ${u.real_name}`)
  loadUsers()
}

onMounted(async () => {
  const [mRes, pRes, sRes] = await Promise.all([api.get('/admin/system/menus'), api.get('/admin/projects'), api.get('/admin/stations')])
  menuTree.value = mRes.data.tree || []
  projects.value = pRes.data.items || []
  stations.value = sRes.data.items || []
  await Promise.all([loadRoles(), loadUsers()])
})
</script>
