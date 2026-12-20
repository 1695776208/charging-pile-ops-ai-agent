const { request } = require('../../utils/request')

Page({
  onWechatPhoneAuth(e) {
    const phoneCode = (e.detail && e.detail.code) || ''
    wx.login({
      success: async (res) => {
        const data = await request({
          url: '/auth/wechat-login',
          method: 'POST',
          data: { code: res.code || 'demo_staff', phone_code: phoneCode }
        })
        if (data.status === 'approved' && data.access_token) {
          wx.setStorageSync('mp_token', data.access_token)
          wx.setStorageSync('mp_user', data.user)
          wx.switchTab({ url: '/pages/workorder/index' })
        } else {
          wx.showModal({ title: '等待管理员授权', content: data.message || '请联系项目管理员确认身份并授权', showCancel: false })
        }
      }
    })
  },
  async onDemoStaffLogin() {
    const data = await request({
      url: '/auth/wechat-login',
      method: 'POST',
      data: { code: 'demo_staff', phone: '13900000004' }
    })
    if (data.access_token) {
      wx.setStorageSync('mp_token', data.access_token)
      wx.setStorageSync('mp_user', data.user)
      wx.switchTab({ url: '/pages/workorder/index' })
    }
  }
})
