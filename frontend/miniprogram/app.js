App({
  globalData: {
    apiBase: 'http://127.0.0.1:18000/api/v1',
    token: '',
    user: null
  },
  onLaunch() {
    this.globalData.token = wx.getStorageSync('mp_token') || ''
    this.globalData.user = wx.getStorageSync('mp_user') || null
  }
})
