const { request } = require('../../utils/request')

Page({
  data: { messages: [] },
  async onShow() {
    if (!wx.getStorageSync('mp_token')) return
    const res = await request({ url: '/messages' })
    this.setData({ messages: res.items || [] })
  },
  async openDetail(e) {
    const detail = await request({ url: `/messages/${e.currentTarget.dataset.id}` })
    const p = detail.detail_payload || {}
    wx.showModal({
      title: detail.title,
      content: `工单：${p.order_no || '-'} ${p.order_name || ''}\n站点：${p.station_name || '-'}\n巡检人：${p.inspector_name || '-'}\n日期：${p.inspect_date || '-'}\n备注：${p.remark || '-'}`,
      showCancel: false
    })
    this.onShow()
  }
})
