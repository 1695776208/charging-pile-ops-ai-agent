import { defineStore } from 'pinia'
import api from '../api/client'

export interface UserInfo {
  id: string
  username: string
  real_name: string
  phone: string
  role_code: string
  role_name: string
  data_scope: string
  project_id?: string
  project_name?: string
  station_id?: string
  station_name?: string
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    token: localStorage.getItem('ops_token') || '',
    user: (JSON.parse(localStorage.getItem('ops_user') || 'null') as UserInfo | null),
    unreadMessages: 0,
  }),
  actions: {
    async login(username: string, password: string) {
      const { data } = await api.post('/auth/login', { username, password })
      this.token = data.access_token
      this.user = data.user
      localStorage.setItem('ops_token', this.token)
      localStorage.setItem('ops_user', JSON.stringify(this.user))
      await this.refreshUnread()
      return data
    },
    async wechatDemoLogin(code: string, phone?: string) {
      const { data } = await api.post('/auth/wechat-login', { code, phone })
      if (data.status === 'approved' && data.access_token) {
        this.token = data.access_token
        this.user = data.user
        localStorage.setItem('ops_token', this.token)
        localStorage.setItem('ops_user', JSON.stringify(this.user))
        await this.refreshUnread()
      }
      return data
    },
    async refreshUnread() {
      if (!this.token) return
      try {
        const { data } = await api.get('/messages', { params: { unread_only: true } })
        this.unreadMessages = data.unread_count || 0
      } catch {
        // ignore
      }
    },
    logout() {
      this.token = ''
      this.user = null
      this.unreadMessages = 0
      localStorage.removeItem('ops_token')
      localStorage.removeItem('ops_user')
    },
  },
})
