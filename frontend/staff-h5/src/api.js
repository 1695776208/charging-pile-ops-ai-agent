import axios from 'axios'

const api = axios.create({ baseURL: '/api/v1' })

api.interceptors.request.use((cfg) => {
  const token = localStorage.getItem('staff_h5_token')
  if (token) cfg.headers.Authorization = `Bearer ${token}`
  return cfg
})

export function cleanText(raw) {
  return String(raw || '')
    .replace(/```[\s\S]*?```/g, '')
    .replace(/\|[\s\-:|]+\|/g, '')
    .replace(/[#*`|]/g, '')
    .replace(/---+/g, ' ')
    .trim()
}

export default api
