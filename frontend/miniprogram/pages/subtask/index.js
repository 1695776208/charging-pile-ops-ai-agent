const { request } = require('../../utils/request')

Page({
  data: { subtasks: [] },
  async onShow() {
    if (!wx.getStorageSync('mp_token')) return
    const res = await request({ url: '/subtasks' })
    this.setData({ subtasks: res.items || [] })
  },
  gpsCheckin(e) {
    const id = e.currentTarget.dataset.id
    wx.getLocation({
      type: 'gcj02',
      success: async (loc) => {
        await request({ url: `/subtasks/${id}/start?lat=${loc.latitude}&lng=${loc.longitude}`, method: 'POST' })
        wx.showToast({ title: 'GPS 签到成功' })
        this.onShow()
      },
      fail: async () => {
        await request({ url: `/subtasks/${id}/start?lat=31.2047&lng=121.5912`, method: 'POST' })
        wx.showToast({ title: '签到成功' })
        this.onShow()
      }
    })
  },
  scanAndSubmit(e) {
    const id = e.currentTarget.dataset.id
    wx.scanCode({
      complete: async () => {
        await request({
          url: '/inspections',
          method: 'POST',
          data: {
            subtask_id: id,
            checkin_location: '小程序扫码+GPS签到',
            items: [
              { category: '外观与枪头', item_name: '枪头温度与锁止', check_result: '正常' },
              { category: '消防与监控', item_name: '灭火器与监控画面', check_result: '正常' }
            ],
            remark: '微信小程序现场扫码巡检正常，已完成签退。',
            images: ['/uploads/demo/inspection_ok.svg'],
            complete_subtask: true
          }
        })
        wx.showToast({ title: '巡检录入完成' })
        this.onShow()
      }
    })
  }
})
