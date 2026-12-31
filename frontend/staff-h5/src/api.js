import axios from 'axios'

const api = axios.create({ baseURL: '/api/v1' })

api.interceptors.request.use((cfg) => {
  const token = localStorage.getItem('staff_h5_token')
  if (token) cfg.headers.Authorization = `Bearer ${token}`
  return cfg
})

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err?.response?.status === 401) {
      localStorage.removeItem('staff_h5_token')
      localStorage.removeItem('staff_h5_user')
      window.location.reload()
    }
    return Promise.reject(err)
  }
)

export function cleanText(raw) {
  return String(raw || '')
    .replace(/&gt;/g, '>')
    .replace(/&lt;/g, '<')
    .replace(/&amp;/g, '&')
    .replace(/&nbsp;/g, ' ')
    .replace(/```[\s\S]*?```/g, '')
    .replace(/\|[\s\-:|]+\|/g, '')
    .replace(/[#*`|]/g, '')
    .replace(/---+/g, ' ')
    .trim()
}

export default api
