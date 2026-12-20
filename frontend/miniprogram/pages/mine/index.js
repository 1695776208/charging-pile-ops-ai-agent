const { request } = require('../../utils/request')

Page({
  data: { user: null },
  async onShow() {
    if (!wx.getStorageSync('mp_token')) {
      wx.navigateTo({ url: '/pages/login/index' })
      return
    }
    const profile = await request({ url: '/user/profile' })
    this.setData({ user: profile })
  },
  logout() {
    wx.removeStorageSync('mp_token')
    wx.removeStorageSync('mp_user')
    wx.navigateTo({ url: '/pages/login/index' })
  }
})
