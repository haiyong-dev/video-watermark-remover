const { getActiveTheme, getThemeClass, syncThemeChrome } = require('../../utils/common')

const guides = [
  { id: 'douyin', name: '抖音', steps: [
    ['打开作品，点「更多」', '进入要保存的视频或图文。下图是海拥自己的作品，点右侧三个点「更多」。看其他作者的作品时，可以点右侧的分享箭头。'],
    ['找到链条图标', '在底部「分享给」面板里，左右滑动最下方的一排图标，点「分享链接」或「复制链接」。如果随后弹出分享文案，再点复制。']
  ] },
  { id: 'kuaishou', name: '快手', steps: [
    ['打开单条快手作品', '从发现页或作者主页点进要保存的短视频，点画面右侧、收藏星标下方的分享箭头。'],
    ['复制快手分享文案', '在「一键分享至」面板最下排，点链条图标「复制链接」。复制的文字可能带有作者名和快手短链，整段保留即可。']
  ] },
  { id: 'xiaohongshu', name: '小红书', steps: [
    ['进入要保存的笔记', '在小红书打开具体的图文或视频笔记，点右上角的分享按钮。'],
    ['复制这篇笔记的链接', '在「分享至」面板最下排，点「问点点」右侧的「复制链接」。如果复制出来的是笔记标题、一段短链和「戳进小红书」等文字，可以一起粘贴。']
  ] },
  { id: 'bilibili', name: '哔哩哔哩', steps: [
    ['打开视频，选好分集', '进入稿件的播放页。有多个分集时，先切到想保存的那一集，再点视频标题下方、收藏星标右侧的分享箭头。'],
    ['复制视频地址', '在「分享」面板上排向左滑动，找到链条图标，点「复制链接」。带有作品标题和 b23.tv 短链的整段文字都可以使用。部分番剧或受限内容可能无法获取视频。']
  ] }
]
Page({
  data: { guides, current: guides[0], active: 0, themeClass: '' },
  onShow() {
    const theme = getActiveTheme()
    this.setData({ themeClass: getThemeClass(theme) })
    syncThemeChrome(theme)
  },
  select(e) {
    const active = Number(e.currentTarget.dataset.index)
    this.setData({ active, current: guides[active] })
  }
})
