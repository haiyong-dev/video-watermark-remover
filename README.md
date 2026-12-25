<div align="center">

# 海拥视频提取去水印（微信小程序 + Python 后端）

**支持抖音 · 快手 · 小红书 · 哔哩哔哩｜无水印原画视频 · 高清原图 · 文案一键提取**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB.svg)](https://www.python.org/)
[![WeChat MiniProgram](https://img.shields.io/badge/WeChat-MiniProgram-07C160.svg)](https://developers.weixin.qq.com/miniprogram/dev/framework/)
[![Docker Ready](https://img.shields.io/badge/Docker-Ready-2496ED.svg)](server/Dockerfile)

</div>

---

## 界面预览 & 在线体验

> **不想自己部署？** 微信扫一扫下方小程序码即可直接免费体验线上版（上线首月免费领取 30 天无广告黑金权益与专属黑金皮肤）。

<div align="center">
  <a href="https://raw.githubusercontent.com/haiyong-dev/video-watermark-remover/main/docs/miniprogram-qr.jpg">
    <img src="docs/miniprogram-qr.jpg" width="220" alt="海拥视频提取去水印 微信小程序码" />
  </a>
  <br />
  <sub>微信扫码或搜索「<b>海拥视频提取去水印</b>」立即体验</sub>
</div>

<br />

<div align="center">
<table>
  <tr>
    <td align="center"><b>🔥 多巴胺橙 · 工作台</b></td>
    <td align="center"><b>🔥 多巴胺橙 · 我的</b></td>
    <td align="center"><b>✦ 曜石黑金 · 工作台</b></td>
  </tr>
  <tr>
    <td align="center"><a href="https://raw.githubusercontent.com/haiyong-dev/video-watermark-remover/main/docs/preview-pop-home.jpg"><img src="docs/preview-pop-home.jpg" width="220" alt="多巴胺橙工作台" /></a></td>
    <td align="center"><a href="https://raw.githubusercontent.com/haiyong-dev/video-watermark-remover/main/docs/preview-pop-mine.jpg"><img src="docs/preview-pop-mine.jpg" width="220" alt="多巴胺橙我的" /></a></td>
    <td align="center"><a href="https://raw.githubusercontent.com/haiyong-dev/video-watermark-remover/main/docs/preview-gold-home.jpg"><img src="docs/preview-gold-home.jpg" width="220" alt="曜石黑金工作台" /></a></td>
  </tr>
  <tr>
    <td align="center"><b>✦ 曜石黑金 · 我的</b></td>
    <td align="center"><b>🌊 清透海洋蓝 · 工作台</b></td>
    <td align="center"><b>🌊 清透海洋蓝 · 我的</b></td>
  </tr>
  <tr>
    <td align="center"><a href="https://raw.githubusercontent.com/haiyong-dev/video-watermark-remover/main/docs/preview-gold-mine.jpg"><img src="docs/preview-gold-mine.jpg" width="220" alt="曜石黑金我的" /></a></td>
    <td align="center"><a href="https://raw.githubusercontent.com/haiyong-dev/video-watermark-remover/main/docs/preview-blue-home.jpg"><img src="docs/preview-blue-home.jpg" width="220" alt="清透海洋蓝工作台" /></a></td>
    <td align="center"><a href="https://raw.githubusercontent.com/haiyong-dev/video-watermark-remover/main/docs/preview-blue-mine.jpg"><img src="docs/preview-blue-mine.jpg" width="220" alt="清透海洋蓝我的" /></a></td>
  </tr>
</table>
</div>

---

## 核心特性

- **多平台解析支持**：支持 **抖音、快手、小红书、哔哩哔哩** 公开分享链接与整段分享文案自动提取。
  - 小红书自动提取 `ci.xiaohongshu.com` 原始高清无水印图，避开 `!h5_1080jpg` 居中水印。
  - 哔哩哔哩内置 `finger/spi` 匿名会话初始化与移动端页面兜底，兼容云服务器 IP。
  - 抖音内置 Playwright 无头浏览器兜底解析。
- **直连 CDN 加速 + 服务器中转兜底**：
  - 图集缩略图、封面与视频播放优先直连平台 CDN，大幅节省个人服务器出网带宽。
  - 保存相册优先走直连高速通道，失败自动无缝回退服务器 `/media/` 中转；同时提供「复制视频直链（浏览器高速下载）」。
- **四套全站主题皮肤**：内置 **清透海洋蓝（免费）、蓝粉梦境（免费）、多巴胺橙（免费）** 与 **✦ 曜石黑金（黑金专享）** 四套皮肤，支持原生顶部导航栏与底部 TabBar 图标动态换色。
- **开箱即用的运营、防刷与合规体系**：
  - 微信 OpenID 静默登录（本地未配 `WECHAT_SECRET` 时自动降级为开发模式，零门槛调试）。
  - 接入微信官方内容安全接口 `wxa/msg_sec_check` (v2)，对用户反馈文本实时安全校验。
  - 每日免费额度（仅限当日有效，北京时间零点重置）+ 首月早鸟黑金领取弹窗 + 公平使用软上限。
  - 滑动窗口按用户 / IP 限频、10 分钟同链接解析结果缓存、单文件带宽大小限制。
  - 内置用户反馈提交页与轻量网页审核台（`/admin/feedback?key=ADMIN_KEY`），采纳建议一键赠送 7 天黑金权益。

---

## 目录结构

```text
├── docs/                   # 界面预览图与体验码
├── miniprogram/            # 微信小程序原生源码
│   ├── assets/             # Logo 与 TabBar 图标（含海洋蓝/香槟金双套）
│   ├── pages/
│   │   ├── home/           # 工作台（剪贴板识别、链接解析、早鸟弹窗）
│   │   ├── result/         # 解析结果（封面按需播、取消下载、图集多选、直连优先）
│   │   ├── mine/           # 我的（皮肤切换、历史记录、已存文本）
│   │   ├── feedback/       # Bug 与优化建议反馈页
│   │   └── guide/          # 四大平台复制链接图文教程
│   ├── utils/              # 公共请求、会话、主题切换工具
│   └── config.js           # 后端 API 地址配置
├── server/                 # Python (aiohttp + SQLite) 解析与转发服务
│   ├── app.py              # 主服务、限流、缓存、转发与反馈审核后台
│   ├── quota.py            # SQLite 额度、黑金权益与反馈存储
│   ├── redbook_share.py    # 小红书无水印解析
│   ├── bilibili_share.py   # 哔哩哔哩解析（含云服务器兼容与兜底）
│   ├── douyin_player.py    # 抖音 Playwright 兜底解析
│   ├── media_limits.py     # 单文件大小限制（默认 50 MB）
│   ├── Dockerfile          # 容器化部署配置
│   └── .env.example        # 环境变量配置示例
└── project.config.json     # 微信开发者工具项目配置（已脱敏为 touristappid）
```

---

## 快速开始

### 1. 启动后端服务

#### 方式 A：本地 Python 启动
```bash
cd server
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
python app.py --host 0.0.0.0 --port 8787
```

#### 方式 B：Docker 一键部署（推荐生产环境）
```bash
cd server
cp .env.example .env
# 按需编辑 .env，填写 WECHAT_APPID、WECHAT_SECRET、SESSION_SECRET、ADMIN_KEY

docker build -t video-watermark-server:1.0 .
mkdir -p ./data
docker run -d \
  --name video-watermark-server \
  --restart unless-stopped \
  -p 127.0.0.1:8787:8787 \
  -v $(pwd)/data:/data \
  --env-file .env \
  video-watermark-server:1.0
```
建议配合 Nginx 配置 HTTPS 反向代理（如将 `https://your-domain.com/video-tools/` 转发至 `http://127.0.0.1:8787/`）。

---

### 2. 运行微信小程序

1. 使用 **微信开发者工具** 导入本项目根目录（默认使用 `touristappid`，可直接预览体验；正式发布请替换为自己的 AppID）。
2. 编辑 `miniprogram/config.js`，将 `apiBase` 改为你的本地或线上 HTTPS 地址。
3. **上线配置提示**：在微信公众平台 →「开发管理 → 开发设置 → 服务器域名」中配置：
   - `request 合法域名`：填写你的后端 HTTPS 域名。
   - `downloadFile 合法域名`：填写你的后端域名，并可按需加入以下常用 CDN 域名以启用直连高速下载（多个域名用英文分号 `;` 分隔）：
     ```text
     https://ci.xiaohongshu.com;https://sns-img-bd.xhscdn.com;https://sns-webpic-qc.xhscdn.com;https://sns-video-bd.xhscdn.com;https://sns-video-qc.xhscdn.com;https://p3-sign.douyinpic.com;https://p9-sign.douyinpic.com;https://p26-sign.douyinpic.com;https://v26-web.douyinvod.com;https://v3-web.douyinvod.com;https://v9-web.douyinvod.com;https://txmov2.a.kwimgs.com;https://alimov2.a.kwimgs.com
     ```

---

## 运行单元测试

```bash
cd server
python -m unittest test_quota.py -v
```

---

## 免责声明

本项目仅供学习交流与处理**本人创作或已获合法授权**的作品使用，请严格遵守各内容平台的服务协议及相关法律法规，切勿用于任何侵权或非法用途。

## License

[MIT License](LICENSE) © 2026 [haiyong-dev](https://github.com/haiyong-dev)
