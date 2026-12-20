const { request } = require('../../utils/request')

Page({
  data: {
    keyword: '',
    summary: { total: 0, pending: 0, completed: 0 },
    orders: []
  },
  onShow() {
    if (!wx.getStorageSync('mp_token')) {
      wx.navigateTo({ url: '/pages/login/index' })
      return
    }
    this.loadOrders()
  },
  onKeyword(e) { this.setData({ keyword: e.detail.value }) },
  async loadOrders() {
    const res = await request({ url: `/work-orders?keyword=${encodeURIComponent(this.data.keyword || '')}` })
    this.setData({ orders: res.items || [], summary: res.summary || this.data.summary })
  },
  async acceptOrder(e) {
    await request({ url: `/work-orders/${e.currentTarget.dataset.id}/accept`, method: 'POST' })
    wx.showToast({ title: '接单成功' })
    this.loadOrders()
  },
  async rejectOrder(e) {
    await request({ url: `/work-orders/${e.currentTarget.dataset.id}/reject`, method: 'POST', data: { reason: '小程序端申请退回改派' } })
    wx.showToast({ title: '已退回工单', icon: 'none' })
    this.loadOrders()
  },
  openNavigation(e) {
    const { lat, lng, name, addr } = e.currentTarget.dataset
    wx.openLocation({ latitude: Number(lat || 31.2047), longitude: Number(lng || 121.5912), name: name || '充电站点', address: addr || '' })
  },
  onShareAppMessage() {
    const first = this.data.orders[0]
    return {
      title: first ? `充电站点导航：${first.station_name}` : '充电桩运维站点位置分享',
      path: '/pages/workorder/index'
    }
  }
})
