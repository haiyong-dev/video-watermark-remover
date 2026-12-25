const {
  buildShareMessage,
  call,
  claimEarlyBird,
  ensureLogin,
  extract,
  fetchQuota,
  getActiveTheme,
  getCachedQuota,
  getThemeClass,
  guide,
  isSupportedLink,
  record,
  resolveLink,
  setThemePref,
  syncThemeChrome
} = require('../../utils/common')

Page({
  data: {
    input: '',
    hasLink: false,
    error: '',
    quotaExceeded: false,
    busy: false,
    navTop: 44,
    navHeight: 32,
    quota: null,
    themeClass: '',
    showVipModal: false,
    vipModalStep: 'claim',
    claimingVip: false,
    clipText: '',
    clipLink: ''
  },
  applyQuota(quota) {
    const q = quota || this.data.quota
    const theme = getActiveTheme(q)
    const patch = {
      themeClass: getThemeClass(theme)
    }
    if (q) {
      patch.quota = q
      patch.quotaExceeded = (q.is_vip || q.total_remaining > 0) ? false : this.data.quotaExceeded
      if (q.can_claim_early_bird && !this.vipModalDismissed && !this.data.showVipModal) {
        patch.showVipModal = true
        patch.vipModalStep = 'claim'
      }
    }
    this.setData(patch)
    syncThemeChrome(theme, { isTab: true, customNav: true })
  },
  openVipModal() {
    this.setData({ showVipModal: true, vipModalStep: 'claim' })
  },
  dismissVipModal() {
    this.vipModalDismissed = true
    this.setData({ showVipModal: false })
  },
  async claimVip() {
    if (this.data.claimingVip) return
    this.setData({ claimingVip: true })
    try {
      const { quota } = await claimEarlyBird()
      this.setData({ quota, vipModalStep: 'claimed' })
    } catch (e) {
      wx.showToast({ title: e.message || '领取失败，请重试', icon: 'none' })
    } finally {
      this.setData({ claimingVip: false })
    }
  },
  chooseGoldSkin() {
    setThemePref('gold')
    this.vipModalDismissed = true
    this.setData({ showVipModal: false })
    this.applyQuota(this.data.quota)
    wx.showToast({ title: '已切换尊享黑金皮肤', icon: 'none' })
  },
  keepBlueSkin() {
    setThemePref('blue')
    this.vipModalDismissed = true
    this.setData({ showVipModal: false })
    this.applyQuota(this.data.quota)
    wx.showToast({ title: '已保留海洋蓝，随时可在「我的」切换', icon: 'none' })
  },
  onLoad(options = {}) {
    try {
      const win = wx.getWindowInfo ? wx.getWindowInfo() : wx.getSystemInfoSync()
      const menu = wx.getMenuButtonBoundingClientRect ? wx.getMenuButtonBoundingClientRect() : null
      const navTop = menu && menu.top ? menu.top : (win.statusBarHeight || 20) + 6
      const navHeight = menu && menu.height ? menu.height : 32
      this.setData({ navTop, navHeight })
    } catch (_) {}
    const cached = getCachedQuota()
    this.applyQuota(cached)
    const inviter = options && options.inviter ? decodeURIComponent(options.inviter) : ''
    ensureLogin(inviter).then(quota => this.applyQuota(quota))
  },
  onShow() {
    const cached = getCachedQuota()
    this.applyQuota(cached)
    const app = getApp().globalData
    if (app.retryLink) {
      this.setData({
        input: app.retryLink,
        hasLink: Boolean(extract(app.retryLink)),
        error: '',
        quotaExceeded: false,
        clipLink: '',
        clipText: ''
      })
      app.retryLink = ''
    }
    fetchQuota().then(quota => this.applyQuota(quota))
  },
  async detectClipboard() {
    if (this.data.busy) return
    try {
      const { data } = await call('getClipboardData', {})
      const text = (data || '').trim().slice(0, 4096)
      const link = extract(text)
      if (!link || !isSupportedLink(link)) return
      if (link === this.lastIgnoredClip || link === extract(this.data.input)) return
      this.setData({ clipText: text, clipLink: link })
    } catch (_) {
      // 用户拒绝或隐私限制时静默忽略
    }
  },
  dismissClip() {
    this.lastIgnoredClip = this.data.clipLink
    this.setData({ clipLink: '', clipText: '' })
  },
  useClipAndParse() {
    const text = this.data.clipText || this.data.clipLink
    this.lastIgnoredClip = this.data.clipLink
    this.setData({
      input: text,
      hasLink: Boolean(extract(text)),
      error: '',
      quotaExceeded: false,
      clipLink: '',
      clipText: ''
    })
    this.parse()
  },
  edit(e) {
    const val = e.detail.value
    this.setData({ input: val, hasLink: Boolean(extract(val)), error: '', quotaExceeded: false })
  },
  clearInput() {
    if (!this.data.busy) this.setData({ input: '', hasLink: false, error: '', quotaExceeded: false })
  },
  async paste() {
    if (this.data.busy) return
    try {
      const { data } = await call('getClipboardData', {})
      const text = (data || '').slice(0, 4096)
      this.setData({
        input: text,
        hasLink: Boolean(extract(text)),
        error: text ? '' : '剪贴板为空，请先复制作品链接。',
        quotaExceeded: false,
        clipLink: '',
        clipText: ''
      })
    } catch (_) {
      this.setData({ error: '请长按输入框，手动粘贴分享链接。' })
    }
  },
  async parse() {
    if (this.data.busy) return
    const link = extract(this.data.input)
    if (!link) return this.setData({ error: '没有找到链接，请从作品分享菜单复制链接。' })
    this.setData({ busy: true, error: '', quotaExceeded: false })
    try {
      const result = await resolveLink(link)
      if (result.quota) this.applyQuota(result.quota)
      getApp().globalData.result = result
      record({ link, title: result.title, platform: result.platform })
      await call('navigateTo', { url: '/pages/result/result?link=' + encodeURIComponent(link) })
    } catch (e) {
      const patch = { error: e.message || '打开结果失败，请重试。' }
      if (e.code === 'QUOTA_EXCEEDED') {
        patch.quotaExceeded = true
        if (e.quota) patch.quota = e.quota
      }
      this.setData(patch)
    } finally {
      this.setData({ busy: false })
    }
  },
  guide,
  onShareAppMessage() { return buildShareMessage() }
})
