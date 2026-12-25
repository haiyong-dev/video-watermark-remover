const { apiBase } = require('../config')
const historyKey = 'haiyong.history.v1'
const tokenKey = 'haiyong.session.token.v1'
const deviceKey = 'haiyong.device.id.v1'
const quotaCacheKey = 'haiyong.quota.cache.v1'
const themePrefKey = 'haiyong.theme.pref.v1'

const SUPPORTED_HOST = /(?:^|\.)(?:douyin\.com|iesdouyin\.com|kuaishou\.com|xhslink\.cn|xhslink\.com|xiaohongshu\.com|b23\.tv|bilibili\.com)$/i

function history() {
  const value = wx.getStorageSync(historyKey)
  return Array.isArray(value) ? value : []
}

function record(item) {
  try {
    const items = history().filter(row => row.link !== item.link)
    wx.setStorageSync(historyKey, [item, ...items].slice(0, 15))
  } catch (_) { /* 存储已满时仍可打开结果。 */ }
}

function extract(text) {
  const match = String(text || '').match(/https?:\/\/[^\s<>"'，。！、；）】》]+/i)
  return match ? match[0].replace(/[.,!;)\]]+$/, '') : ''
}

function isSupportedLink(url) {
  if (!url) return false
  const m = String(url).match(/^https?:\/\/([^/?#]+)/i)
  return Boolean(m && SUPPORTED_HOST.test(m[1]))
}

function call(api, options) {
  return new Promise((resolve, reject) => wx[api]({ ...options, success: resolve, fail: reject }))
}

function getDeviceId() {
  let id = ''
  try { id = wx.getStorageSync(deviceKey) || '' } catch (_) {}
  if (!id) {
    id = 'd' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10)
    try { wx.setStorageSync(deviceKey, id) } catch (_) {}
  }
  return id
}

function getToken() {
  const app = getApp()
  if (app && app.globalData && app.globalData.token) return app.globalData.token
  try {
    const saved = wx.getStorageSync(tokenKey) || ''
    if (saved && app && app.globalData) app.globalData.token = saved
    return saved
  } catch (_) { return '' }
}

function getCachedQuota() {
  const app = getApp()
  if (app && app.globalData && app.globalData.quota) return app.globalData.quota
  try {
    const saved = wx.getStorageSync(quotaCacheKey)
    if (saved && typeof saved === 'object') {
      if (app && app.globalData) app.globalData.quota = saved
      return saved
    }
  } catch (_) {}
  return null
}

function getThemePref() {
  try { return wx.getStorageSync(themePrefKey) || 'blue' } catch (_) { return 'blue' }
}

function setThemePref(mode) {
  try { wx.setStorageSync(themePrefKey, mode) } catch (_) {}
}

function getActiveTheme(quota) {
  const pref = getThemePref()
  const q = quota || getCachedQuota()
  if (pref === 'gold') {
    return (q && q.is_vip) ? 'gold' : 'blue'
  }
  if (pref === 'pink') return 'pink'
  if (pref === 'pop') return 'pop'
  return 'blue'
}

function getThemeClass(theme) {
  if (theme === 'gold') return 'theme-gold'
  if (theme === 'pink') return 'theme-pink'
  if (theme === 'pop') return 'theme-pop'
  return ''
}

function isGoldActive(quota) {
  return getActiveTheme(quota) === 'gold'
}

function syncThemeChrome(themeOrGold, { isTab = false, customNav = false } = {}) {
  const theme = typeof themeOrGold === 'string' ? themeOrGold : (themeOrGold ? 'gold' : 'blue')
  const isGold = theme === 'gold'
  const isPink = theme === 'pink'
  const isPop = theme === 'pop'
  if (!customNav && wx.setNavigationBarColor) {
    wx.setNavigationBarColor({
      frontColor: isGold ? '#ffffff' : '#000000',
      backgroundColor: isGold ? '#0B0D12' : (isPop ? '#FF6E2E' : (isPink ? '#F7F0F5' : '#F4F7FA')),
      animation: { duration: 180, timingFunc: 'easeInOut' },
      fail: () => {}
    })
  }
  if (isTab && wx.setTabBarStyle) {
    wx.setTabBarStyle({
      color: isPop ? '#9B96B0' : (isGold ? '#6B7280' : '#94A3B8'),
      selectedColor: isPop ? '#D4FA47' : (isGold ? '#E5C78B' : (isPink ? '#7B9DC6' : '#2563EB')),
      backgroundColor: isPop ? '#18152A' : (isGold ? '#12141B' : '#FFFFFF'),
      borderStyle: (isGold || isPop) ? 'black' : 'white',
      fail: () => {}
    })
  }
  if (isTab && wx.setTabBarItem) {
    const homeIcon = isPop ? 'assets/home-pop.png' : (isGold ? 'assets/home-gold.png' : (isPink ? 'assets/home-pink.png' : 'assets/home-on.png'))
    const mineIcon = isPop ? 'assets/mine-pop.png' : (isGold ? 'assets/mine-gold.png' : (isPink ? 'assets/mine-pink.png' : 'assets/mine-on.png'))
    wx.setTabBarItem({ index: 0, selectedIconPath: homeIcon, fail: () => {} })
    wx.setTabBarItem({ index: 1, selectedIconPath: mineIcon, fail: () => {} })
  }
}

function setSession(token, quota) {
  const app = getApp()
  if (token) {
    if (app && app.globalData) app.globalData.token = token
    try { wx.setStorageSync(tokenKey, token) } catch (_) {}
  }
  if (quota) {
    if (app && app.globalData) app.globalData.quota = quota
    try { wx.setStorageSync(quotaCacheKey, quota) } catch (_) {}
  }
}

let loginPromise = null
async function ensureLogin(inviterId = '') {
  const app = getApp()
  const pending = inviterId || (app && app.globalData && app.globalData.pendingInviter) || ''
  if (loginPromise) return loginPromise
  loginPromise = (async () => {
    let code = ''
    try {
      const loginRes = await call('login', {})
      code = loginRes.code || ''
    } catch (_) {}
    try {
      const res = await call('request', {
        url: apiBase + '/api/login',
        method: 'POST',
        data: { code, inviter_id: pending, device_id: getDeviceId() },
        timeout: 12000
      })
      if (res.statusCode === 200 && res.data && res.data.token) {
        setSession(res.data.token, res.data.quota)
        if (app && app.globalData) app.globalData.pendingInviter = ''
        return res.data.quota || null
      }
    } catch (_) {}
    return (app && app.globalData && app.globalData.quota) || null
  })().finally(() => { loginPromise = null })
  return loginPromise
}

async function claimEarlyBird() {
  let token = getToken()
  if (!token) {
    await ensureLogin()
    token = getToken()
  }
  const res = await call('request', {
    url: apiBase + '/api/claim-early-bird',
    method: 'POST',
    header: token ? { 'X-Session-Token': token } : {},
    timeout: 12000
  })
  const data = res.data || {}
  if (res.statusCode !== 200 || !data.quota) {
    throw new Error(data.message || '领取失败，请稍后重试。')
  }
  setSession('', data.quota)
  return data
}

async function fetchFeedbacks() {
  let token = getToken()
  if (!token) {
    await ensureLogin()
    token = getToken()
  }
  const res = await call('request', {
    url: apiBase + '/api/feedback',
    method: 'GET',
    header: token ? { 'X-Session-Token': token } : {},
    timeout: 10000
  })
  if (res.statusCode === 200 && res.data && Array.isArray(res.data.items)) {
    return res.data.items
  }
  return []
}

async function submitFeedback(payload, _retried = false) {
  let token = getToken()
  if (!token) {
    await ensureLogin()
    token = getToken()
  }
  const res = await call('request', {
    url: apiBase + '/api/feedback',
    method: 'POST',
    header: token ? { 'X-Session-Token': token } : {},
    data: payload,
    timeout: 12000
  })
  const data = res.data || {}
  if ((res.statusCode === 401 || data.code === 'RELOGIN_REQUIRED') && !_retried) {
    await ensureLogin()
    return submitFeedback(payload, true)
  }
  if (res.statusCode !== 200 || !data.item) {
    throw new Error(data.message || '提交失败，请稍后重试。')
  }
  return data.item
}

async function fetchQuota() {
  const token = getToken()
  if (!token) return ensureLogin()
  try {
    const res = await call('request', {
      url: apiBase + '/api/quota',
      method: 'GET',
      header: { 'X-Session-Token': token },
      timeout: 10000
    })
    if (res.statusCode === 200 && res.data && res.data.quota) {
      setSession('', res.data.quota)
      return res.data.quota
    }
  } catch (_) {}
  const app = getApp()
  return (app && app.globalData && app.globalData.quota) || null
}

async function resolveLink(link) {
  let token = getToken()
  if (!token) {
    await ensureLogin()
    token = getToken()
  }
  let response
  try {
    response = await call('request', {
      url: apiBase + '/api/parse',
      method: 'POST',
      header: token ? { 'X-Session-Token': token } : {},
      data: { link },
      timeout: 35000
    })
  } catch (_) {
    throw new Error('无法连接解析服务，请检查网络或稍后重试。')
  }
  const data = response.data || {}
  if (data.quota) setSession('', data.quota)
  if (response.statusCode === 402 || data.code === 'QUOTA_EXCEEDED') {
    const err = new Error(data.message || '今日免费解析次数已用完，明天零点自动重置。')
    err.code = 'QUOTA_EXCEEDED'
    err.quota = data.quota || null
    throw err
  }
  if (response.statusCode !== 200 || !Array.isArray(data.items) || !data.items.length) {
    throw new Error(data.message || '解析服务暂时不可用。')
  }
  return {
    ...data,
    link,
    cover: data.cover ? apiBase + data.cover : '',
    directCover: data.direct_cover || '',
    items: data.items.map(path => apiBase + path),
    directItems: Array.isArray(data.direct_items) ? data.direct_items : []
  }
}

async function saveFile(kind, filePath) {
  const api = kind === 'video' ? 'saveVideoToPhotosAlbum' : 'saveImageToPhotosAlbum'
  const settings = await call('getSetting', {})
  if (settings.authSetting['scope.writePhotosAlbum'] === false) {
    const answer = await call('showModal', { title: '需要相册权限', content: '允许写入相册后即可保存作品。', confirmText: '去设置' })
    if (!answer.confirm) return false
    const updated = await call('openSetting', {})
    if (!updated.authSetting['scope.writePhotosAlbum']) return false
  }
  await call(api, { filePath })
  return true
}

function buildShareMessage() {
  return {
    title: '海拥视频提取去水印 - 支持抖音/快手/小红书/B站',
    path: '/pages/home/home'
  }
}

function guide() {
  wx.navigateTo({ url: '/pages/guide/guide' })
}

module.exports = {
  buildShareMessage,
  call,
  claimEarlyBird,
  ensureLogin,
  extract,
  fetchFeedbacks,
  fetchQuota,
  getActiveTheme,
  getCachedQuota,
  getThemeClass,
  getThemePref,
  guide,
  history,
  historyKey,
  isGoldActive,
  isSupportedLink,
  record,
  resolveLink,
  saveFile,
  setThemePref,
  submitFeedback,
  syncThemeChrome
}
