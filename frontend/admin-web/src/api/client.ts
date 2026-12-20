import axios from 'axios'
import { message } from 'ant-design-vue'

const api = axios.create({
  baseURL: '/api/v1',
  timeout: 45000,
})

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('ops_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

api.interceptors.response.use(
  (res) => res,
  (err) => {
    const detail = err?.response?.data?.detail || err.message || '请求失败'
    if (err?.response?.status === 401) {
      localStorage.removeItem('ops_token')
      localStorage.removeItem('ops_user')
      if (!window.location.pathname.includes('/login')) {
        window.location.href = '/login'
      }
    } else {
      message.error(String(detail))
    }
    return Promise.reject(err)
  }
)

export async function downloadBlob(url: string, fallbackName: string) {
  const hide = message.loading('正在生成并导出 Excel 文件，请稍候...', 0)
  try {
    const res = await api.get(url, { responseType: 'blob' })
    const blob = new Blob([res.data])
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = fallbackName
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(link.href)
    message.success(`导出成功：${fallbackName}`)
  } finally {
    hide()
  }
}

export default api
