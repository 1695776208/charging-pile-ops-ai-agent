const app = getApp()

function request({ url, method = 'GET', data = {} }) {
  const token = wx.getStorageSync('mp_token') || (app && app.globalData.token) || ''
  const base = (app && app.globalData.apiBase) || 'http://127.0.0.1:18000/api/v1'
  return new Promise((resolve, reject) => {
    wx.request({
      url: `${base}${url}`,
      method,
      data,
      header: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {})
      },
      success(res) {
        if (res.statusCode === 401) {
          wx.removeStorageSync('mp_token')
          wx.navigateTo({ url: '/pages/login/index' })
          return reject(new Error('未登录或登录已过期'))
        }
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(res.data)
        } else {
          wx.showToast({ title: (res.data && res.data.detail) || '请求失败', icon: 'none' })
          reject(res.data)
        }
      },
      fail(err) {
        wx.showToast({ title: '网络连接失败', icon: 'none' })
        reject(err)
      }
    })
  })
}

module.exports = { request }
