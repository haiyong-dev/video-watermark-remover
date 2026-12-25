const {
  buildShareMessage,
  call,
  fetchQuota,
  getActiveTheme,
  getCachedQuota,
  getThemeClass,
  history,
  historyKey,
  setThemePref,
  syncThemeChrome
} = require('../../utils/common')
const savedText = require('../../utils/saved-text')

Page({
  data: { items: [], notes: [], quota: null, theme: 'blue', themeClass: '' },
  applyQuota(quota) {
    const q = quota || this.data.quota
    const theme = getActiveTheme(q)
    this.setData({ quota: q, theme, themeClass: getThemeClass(theme) })
    syncThemeChrome(theme, { isTab: true })
  },
  onShow() {
    this.setData({ items: history(), notes: savedText.list() })
    const cached = getCachedQuota()
    this.applyQuota(cached)
    fetchQuota().then(quota => {
      if (quota) this.applyQuota(quota)
    })
  },
  switchSkin(e) {
    const mode = e.currentTarget.dataset.mode
    if (mode === 'gold' && (!this.data.quota || !this.data.quota.is_vip)) {
      return wx.showToast({ title: '领取黑金权益后即可切换专属皮肤', icon: 'none' })
    }
    setThemePref(mode)
    this.applyQuota(this.data.quota)
    const names = { blue: '清透海洋蓝', pink: '蓝粉梦境', pop: '多巴胺橙', gold: '尊享黑金皮肤' }
    wx.showToast({ title: '已切换' + (names[mode] || '默认皮肤'), icon: 'none' })
  },
  async readNote(e) {
    const note = this.data.notes[e.currentTarget.dataset.index]
    const parts = [note.title, note.caption].filter(Boolean)
    const content = [...new Set(parts)].join('\n\n')
    const answer = await call('showModal', { title: '已存文本', content, confirmText: '复制', cancelText: '关闭' })
    if (answer.confirm) wx.setClipboardData({ data: content })
  },
  again(e) {
    getApp().globalData.retryLink = this.data.items[e.currentTarget.dataset.index].link
    wx.switchTab({ url: '/pages/home/home' })
  },
  async clear() {
    const res = await call('showModal', { title: '清空最近解析？', content: '将删除本机的链接记录。', confirmText: '清空' })
    if (res.confirm) {
      wx.removeStorageSync(historyKey)
      this.setData({ items: [] })
    }
  },
  openFeedback() {
    wx.navigateTo({ url: '/pages/feedback/feedback' })
  },
  onShareAppMessage() { return buildShareMessage() }
})
