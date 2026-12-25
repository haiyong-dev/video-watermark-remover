const { buildShareMessage, getActiveTheme, getThemeClass, resolveLink, saveFile, syncThemeChrome } = require('../../utils/common')
const { keep } = require('../../utils/saved-text')

Page({
  data: {
    result: null,
    slides: [],
    tabs: [],
    tab: 0,
    coverIndex: -1,
    selectedCount: 0,
    playing: false,
    videoSrc: '',
    routeLabel: '',
    theme: 'blue',
    themeClass: '',
    busy: false,
    error: '',
    status: ''
  },
  onShow() {
    const theme = getActiveTheme()
    this.setData({ theme, themeClass: getThemeClass(theme) })
    syncThemeChrome(theme)
  },
  async onLoad(options = {}) {
    let result = getApp().globalData.result
    try {
      const link = options.link ? decodeURIComponent(options.link) : ''
      if (link && (!result || result.link !== link)) {
        this.setData({ restoring: true })
        result = await resolveLink(link)
      }
    } catch (err) {
      if (!this.closed) this.setData({ restoring: false, error: err.message || '恢复作品失败，请重新解析。' })
      return
    }
    if (!result || this.closed) return
    const gallery = result.kind === 'image'
    const relayUrls = gallery ? result.items.slice() : []
    const directUrls = gallery && Array.isArray(result.directItems) ? result.directItems.slice() : []
    const cover = result.cover || (gallery ? relayUrls[0] : '')
    const directCover = result.directCover || (gallery ? (directUrls[0] || '') : '')
    let coverIndex = cover ? relayUrls.indexOf(cover) : -1
    if (cover && coverIndex < 0) {
      coverIndex = relayUrls.length
      relayUrls.push(cover)
      directUrls.push(directCover)
    }

    this.pending = new Map()
    this.imageTasks = new Set()
    const caption = result.caption || result.title || ''
    const title = (result.title || caption).split(/\s+#|\n/)[0].trim() || '未命名作品'
    const directVideo = !gallery && result.directItems && result.directItems[0] ? result.directItems[0] : ''
    const preferDirectVideo = Boolean(directVideo && result.platform !== '哔哩哔哩')
    const slides = relayUrls.map((url, idx) => {
      const directUrl = directUrls[idx] || ''
      const preferDirectImg = Boolean(directUrl && result.platform !== '哔哩哔哩')
      return {
        url,
        directUrl,
        previewUrl: preferDirectImg ? directUrl : url,
        triedRelayPreview: !preferDirectImg,
        file: '',
        saved: false,
        failed: false,
        checked: gallery && idx < result.items.length
      }
    })

    this.setData({
      result,
      title,
      caption,
      coverIndex,
      selectedCount: gallery ? result.items.length : 0,
      videoSrc: preferDirectVideo ? directVideo : (result.items[0] || ''),
      tabs: [gallery ? '图集' : '视频', '封面', '标题', '文案'],
      slides
    })
  },
  backHome() {
    wx.switchTab({ url: '/pages/home/home' })
  },
  startPlay() {
    this.setData({ playing: true, error: '' })
  },
  copyDirectVideo() {
    const { result } = this.data
    if (!result) return
    const link = (result.directItems && result.directItems[0]) || (result.items && result.items[0]) || ''
    if (!link) return
    wx.setClipboardData({
      data: link,
      success: () => {
        wx.showModal({
          title: '已复制视频直链',
          content: '粘贴到手机浏览器（如 Safari / 夸克 / Chrome）打开即可满速下载，不经过中转服务器。',
          showCancel: false,
          confirmText: '知道了'
        })
      }
    })
  },
  cancelDownload() {
    if (!this.videoTask) return
    this.downloadCanceled = true
    try { this.videoTask.abort() } catch (_) {}
    this.videoTask = null
    this.setData({ busy: false, downloading: false, status: '', amount: '', percent: null, routeLabel: '', error: '' })
    wx.showToast({ title: '已取消下载', icon: 'none' })
  },
  toggleSelect(e) {
    const index = Number(e.currentTarget.dataset.index)
    const next = !this.data.slides[index].checked
    const count = this.data.selectedCount + (next ? 1 : -1)
    this.setData({ [`slides[${index}].checked`]: next, selectedCount: Math.max(0, count) })
  },
  toggleSelectAll() {
    const total = this.data.result ? this.data.result.items.length : 0
    const selectAll = this.data.selectedCount < total
    const patch = { selectedCount: selectAll ? total : 0 }
    for (let i = 0; i < total; i++) {
      patch[`slides[${i}].checked`] = selectAll
    }
    this.setData(patch)
  },
  switchTab(e) { this.setData({ tab: Number(e.currentTarget.dataset.index), error: '' }) },
  retry(e) {
    const index = Number(e.currentTarget.dataset.index)
    const slide = this.data.slides[index]
    if (!slide) return
    this.setData({ [`slides[${index}].failed`]: false, [`slides[${index}].previewUrl`]: slide.url, [`slides[${index}].triedRelayPreview`]: true })
  },
  preview(e) {
    const index = Number(e.currentTarget.dataset.index)
    const slides = this.data.slides
    const pick = s => s.file || s.previewUrl || s.url
    const urls = this.data.tab === 1
      ? [pick(slides[index])]
      : slides.slice(0, this.data.result.items.length).map(pick)
    wx.previewImage({ urls, current: pick(slides[index]) })
  },
  copy() { wx.setClipboardData({ data: this.data.tab === 2 ? this.data.title : this.data.caption }) },
  _downloadOne(url, timeout) {
    let task
    return new Promise((resolve, reject) => {
      task = wx.downloadFile({
        url,
        timeout,
        success: res => {
          if (res.statusCode === 200 && res.tempFilePath) resolve(res.tempFilePath)
          else reject(new Error('HTTP ' + res.statusCode))
        },
        fail: reject
      })
      this.imageTasks.add(task)
    }).finally(() => {
      if (task) this.imageTasks.delete(task)
    })
  },
  imageFile(index) {
    const slide = this.data.slides[index]
    if (slide.file) return Promise.resolve(slide.file)
    if (this.pending.has(index)) return this.pending.get(index)
    this.setData({ [`slides[${index}].failed`]: false })

    const tryDirect = Boolean(slide.directUrl && this.data.result && this.data.result.platform !== '哔哩哔哩')
    const request = (async () => {
      if (tryDirect) {
        try {
          return await this._downloadOne(slide.directUrl, 15000)
        } catch (_) {
          // 直连失败（如未在合法域名列表或防盗链 403）时，静默回退服务器中转
        }
      }
      return await this._downloadOne(slide.url, 45000)
    })().then(file => {
      if (!this.closed) this.setData({ [`slides[${index}].file`]: file })
      return file
    }).catch(error => {
      if (!this.closed) this.setData({ [`slides[${index}].failed`]: true })
      throw error
    }).finally(() => {
      this.pending.delete(index)
    })

    this.pending.set(index, request)
    return request
  },
  imageError(e) {
    const index = Number(e.currentTarget.dataset.index)
    const slide = this.data.slides[index]
    if (!slide || this.closed) return
    // 直连预览失败时自动切回服务器中转地址
    if (!slide.triedRelayPreview && slide.previewUrl !== slide.url) {
      this.setData({
        [`slides[${index}].previewUrl`]: slide.url,
        [`slides[${index}].triedRelayPreview`]: true
      })
      return
    }
    this.setData({ [`slides[${index}].failed`]: true })
  },
  mediaError() {
    const relay = this.data.result && this.data.result.items ? this.data.result.items[0] : ''
    if (relay && this.data.videoSrc !== relay) {
      // 视频直连播放失败时自动回退服务器中转播放
      this.setData({ videoSrc: relay, error: '' })
      return
    }
    this.setData({ error: '视频在线播放受限，可直接点下方「保存」或「复制视频直链」到浏览器观看。' })
  },
  onUnload() {
    this.closed = true
    if (this.videoTask) this.videoTask.abort()
    if (this.imageTasks) this.imageTasks.forEach(task => task.abort())
  },
  _streamVideo(url, routeLabel, timeout) {
    this.setData({ downloading: true, percent: 0, amount: '', routeLabel, status: '正在下载视频' })
    return new Promise((resolve, reject) => {
      const task = wx.downloadFile({
        url,
        timeout,
        success: res => {
          if (res.statusCode === 200 && res.tempFilePath) resolve(res)
          else reject(new Error('HTTP ' + res.statusCode))
        },
        fail: reject
      })
      this.videoTask = task
      task.onProgressUpdate(({ totalBytesWritten, totalBytesExpectedToWrite }) => {
        if (this.closed || this.videoTask !== task) return
        const written = Math.max(0, totalBytesWritten || 0)
        const total = totalBytesExpectedToWrite
        const mb = bytes => (bytes / 1000000).toFixed(1) + ' MB'
        const percent = total > 0 ? Math.min(100, Math.floor(100 * written / total)) : null
        const amount = total > 0 ? mb(written) + ' / ' + mb(total) : '已下载 ' + mb(written)
        if (amount !== this.data.amount || percent !== this.data.percent) this.setData({ amount, percent })
      })
    }).finally(() => { this.videoTask = null })
  },
  async downloadVideo(directUrl, relayUrl, platform) {
    this.downloadCanceled = false
    if (directUrl && platform !== '哔哩哔哩') {
      try {
        return await this._streamVideo(directUrl, '直连高速通道', 60000)
      } catch (_) {
        if (this.closed || this.downloadCanceled) throw new Error('canceled')
        // 直连未配置域名或触发防盗链时，自动无缝回退服务器中转
      }
    }
    return await this._streamVideo(relayUrl, '服务器中转通道', 180000)
  },
  async save(e) {
    if (this.data.busy) return
    const { mode, index } = e.currentTarget.dataset
    const { result, title, caption, coverIndex, tab, slides } = this.data
    if (mode === 'selected' && !this.data.selectedCount) {
      return wx.showToast({ title: '请先勾选要保存的图片', icon: 'none' })
    }
    this.setData({ busy: true, status: '正在保存', error: '' })
    let written = 0
    try {
      if (mode === 'all' || mode === 'text') {
        const fields = mode === 'all' ? { title, caption } : (tab === 2 ? { title } : { caption })
        keep(result.link || result.platform + title, title, fields)
      }
      if ((mode === 'video' || mode === 'all') && result.kind === 'video' && !this.videoSaved) {
        const directUrl = (result.directItems && result.directItems[0]) || ''
        const res = await this.downloadVideo(directUrl, result.items[0], result.platform)
        if (this.closed || this.downloadCanceled) return
        this.setData({ downloading: false, routeLabel: '', status: '正在写入相册' })
        if (!await saveFile('video', res.tempFilePath)) return
        this.videoSaved = true
        written++
      }
      const indices = []
      if (mode === 'one') indices.push(Number(index))
      if ((mode === 'all' || mode === 'gallery') && result.kind === 'image') {
        result.items.forEach((_, i) => indices.push(i))
      }
      if (mode === 'selected' && result.kind === 'image') {
        result.items.forEach((_, i) => { if (slides[i] && slides[i].checked) indices.push(i) })
      }
      if (mode === 'all' && coverIndex >= 0 && !indices.includes(coverIndex)) indices.push(coverIndex)
      for (const [position, i] of indices.entries()) {
        if (this.closed) return
        if (this.data.slides[i].saved && mode !== 'one') continue
        this.setData({ status: '正在保存 ' + (position + 1) + '/' + indices.length })
        const file = await this.imageFile(i)
        if (this.closed || !await saveFile('image', file)) return
        written++
        if (!this.closed) this.setData({ [`slides[${i}].saved`]: true })
      }
      if (!this.closed) wx.showToast({ title: mode === 'text' ? '已存入「我的」' : '保存完成', icon: 'success' })
    } catch (err) {
      if (!this.closed && !this.downloadCanceled) {
        this.setData({ error: (written ? '本次已保存 ' + written + ' 项。' : '') + (err.message || '保存中断，请检查相册权限后重试。') })
      }
    } finally {
      this.downloadCanceled = false
      if (!this.closed) this.setData({ busy: false, downloading: false, routeLabel: '', status: '' })
    }
  },
  onShareAppMessage() { return buildShareMessage() }
})
