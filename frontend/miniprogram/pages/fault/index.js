const { request } = require('../../utils/request')

Page({
  data: {
    summary: { reported_total: 0, verified_count: 0, pending_count: 0 },
    faults: [],
    defaultStationId: '',
    desc: ''
  },
  async onShow() {
    if (!wx.getStorageSync('mp_token')) return
    const [fRes, cRes] = await Promise.all([request({ url: '/faults' }), request({ url: '/faults/cascade' })])
    this.setData({
      faults: fRes.items || [],
      summary: fRes.summary || this.data.summary,
      defaultStationId: (cRes.stations && cRes.stations[0] && cRes.stations[0].id) || ''
    })
  },
  onDesc(e) { this.setData({ desc: e.detail.value }) },
  saveDraft() { this._submitReport(true) },
  confirmReport() { this._submitReport(false) },
  async _submitReport(save_as_draft) {
    if (!this.data.desc) return wx.showToast({ title: '请填写故障描述', icon: 'none' })
    await request({
      url: '/faults/report',
      method: 'POST',
      data: { station_id: this.data.defaultStationId, fault_level: '严重', description: this.data.desc, save_as_draft }
    })
    wx.showToast({ title: save_as_draft ? '草稿已保存' : '故障已上报' })
    this.setData({ desc: '' })
    this.onShow()
  },
  async verifyPass(e) {
    const { id, level } = e.currentTarget.dataset
    await request({
      url: '/faults/verify',
      method: 'POST',
      data: { fault_id: id, verify_status: '核查通过', verify_level: level, verify_desc: '小程序现场复核通过', auto_create_work_order: true }
    })
    wx.showToast({ title: '已核查通过' })
    this.onShow()
  },
  async aiDiagnose(e) {
    const res = await request({ url: '/ai/fault/diagnose', method: 'POST', data: { description: e.currentTarget.dataset.desc } })
    wx.showModal({ title: 'AI 根因诊断结论', content: res.diagnosis_text || '暂无结论', showCancel: false })
  }
})
