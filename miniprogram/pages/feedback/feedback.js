const { fetchFeedbacks, getActiveTheme, getThemeClass, submitFeedback, syncThemeChrome } = require('../../utils/common')

Page({
  data: {
    kind: 'idea',
    content: '',
    contact: '',
    busy: false,
    error: '',
    items: [],
    themeClass: ''
  },
  onShow() {
    const theme = getActiveTheme()
    this.setData({ themeClass: getThemeClass(theme) })
    syncThemeChrome(theme)
    this.loadList()
  },
  async loadList() {
    try {
      const items = await fetchFeedbacks()
      this.setData({ items })
    } catch (_) {}
  },
  pickKind(e) {
    this.setData({ kind: e.currentTarget.dataset.kind, error: '' })
  },
  onContent(e) {
    this.setData({ content: e.detail.value, error: '' })
  },
  onContact(e) {
    this.setData({ contact: e.detail.value })
  },
  async submit() {
    if (this.data.busy) return
    const text = (this.data.content || '').trim()
    if (text.length < 5) {
      return this.setData({ error: '请至少输入 5 个字，方便我们准确定位问题或理解建议。' })
    }
    this.setData({ busy: true, error: '' })
    try {
      const item = await submitFeedback({
        kind: this.data.kind,
        content: text,
        contact: (this.data.contact || '').trim()
      })
      this.setData({
        content: '',
        contact: '',
        items: [item, ...this.data.items]
      })
      wx.showToast({ title: '提交成功，感谢反馈', icon: 'success' })
    } catch (e) {
      this.setData({ error: e.message || '提交失败，请稍后重试。' })
    } finally {
      this.setData({ busy: false })
    }
  }
})
