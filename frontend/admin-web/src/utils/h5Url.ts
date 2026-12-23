/**
 * 根据当前访问方式自适应解析员工端 H5 地址：
 * - 显式配置 VITE_STAFF_H5_URL 时优先使用；
 * - 本地 Vite 开发 (:15173) -> :15174；
 * - 轻量容器 (:18080) -> :18081；
 * - 其他带端口环境 -> 同主机 :18081；无端口域名 -> /h5/
 */
export function getStaffH5Url(): string {
  const override = String((import.meta as { env?: Record<string, string> }).env?.VITE_STAFF_H5_URL || '').trim()
  if (override) return override
  if (typeof window === 'undefined') return 'http://localhost:15174'
  const { protocol, hostname, port, origin } = window.location
  if (port === '15173' || (!port && (hostname === 'localhost' || hostname === '127.0.0.1'))) {
    return `${protocol}//${hostname}:15174`
  }
  if (port) {
    return `${protocol}//${hostname}:18081`
  }
  return `${origin}/h5/`
}

export function getStaffH5PortLabel(): string {
  if (typeof window === 'undefined') return '15174'
  const { port } = window.location
  if (!port || port === '15173') return '15174'
  return '18081'
}
