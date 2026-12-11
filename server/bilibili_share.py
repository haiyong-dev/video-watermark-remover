"""解析哔哩哔哩分享链接，兼容云服务器 IP 的 buvid3/buvid4 会话初始化与移动端兜底。"""
import json
import re
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
from media_limits import MAX_BYTES, MAX_MEDIA_MB
from parse_video_py.parser.base import VideoAuthor, VideoInfo
from parse_video_py.parser.bilibili import BiliBili


BILI_PATH = r"/(?:video/BV[A-Za-z0-9]+|bangumi/play/ep\d+)/?"
DESKTOP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
    "Origin": "https://www.bilibili.com",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)


class EpisodeUnavailable(ValueError):
    pass


class FileTooLarge(ValueError):
    pass


class BiliShare(BiliBili):
    async def _init_session(self, client):
        """初始化匿名 buvid3 / buvid4 Cookie，降低云服务器 IP 触发 412 风控的概率。"""
        try:
            resp = await client.get("https://api.bilibili.com/x/frontend/finger/spi", timeout=8)
            if resp.status_code == 200:
                data = (resp.json().get("data") or {})
                if data.get("b_3"):
                    client.cookies.set("buvid3", data["b_3"], domain=".bilibili.com")
                if data.get("b_4"):
                    client.cookies.set("buvid4", data["b_4"], domain=".bilibili.com")
        except Exception:
            pass

    async def parse_share_url(self, url):
        target = urlsplit(url)
        async with httpx.AsyncClient(headers=DESKTOP_HEADERS, timeout=15) as client:
            if target.hostname == "b23.tv":
                ep = re.fullmatch(r"/ep(\d+)/?", target.path)
                if ep:
                    await self._init_session(client)
                    return await self.episode(client, ep[1])
                response = await client.get(url, follow_redirects=False)
                target = urlsplit(response.headers.get("location", ""))
            if target.hostname not in ("www.bilibili.com", "m.bilibili.com"):
                raise ValueError("无效的作品分享链接")
            await self._init_session(client)
            ep = re.fullmatch(r"/bangumi/play/ep(\d+)/?", target.path)
            if ep:
                return await self.episode(client, ep[1])
            match = re.fullmatch(r"/video/(BV[A-Za-z0-9]+)/?", target.path)
            if not match:
                raise ValueError("无法识别 BV 号")
            qs = parse_qs(target.query)
            try:
                page_num = max(1, int((qs.get("p") or ["1"])[0]))
            except ValueError:
                page_num = 1
            return await self.public_video(client, match[1], page_num=page_num)

    async def _fetch_mobile_fallback(self, client, bvid):
        """当云服务器 IP 调用 web-interface/view 受限时，从移动端公开页提取视频元信息与直链。"""
        resp = await client.get(
            f"https://m.bilibili.com/video/{bvid}",
            headers={"User-Agent": MOBILE_UA, "Referer": "https://m.bilibili.com/"},
            follow_redirects=True,
        )
        if resp.status_code != 200:
            return None
        html = resp.text
        ready_url = ""
        m_url = re.search(r"readyVideoUrl\s*:\s*'([^']+)'", html)
        if m_url:
            ready_url = m_url.group(1).replace("\\u002F", "/")
        title = ""
        m_title = re.search(r'<title[^>]*>([^<]+)</title>', html)
        if m_title:
            title = re.sub(r"_哔哩哔哩.*$", "", m_title.group(1)).strip()
        cover = ""
        m_cover = re.search(r'property="og:image"\s+content="([^"]+)"', html)
        if m_cover:
            cover = m_cover.group(1)
            if cover.startswith("//"):
                cover = "https:" + cover
        cid = None
        m_cid = re.search(r'"cid"\s*:\s*(\d+)', html)
        if m_cid:
            cid = int(m_cid.group(1))
        author = ""
        m_author = re.search(r'"owner"\s*:\s*\{[^}]*"name"\s*:\s*"([^"]+)"', html)
        if m_author:
            author = m_author.group(1)
        return {"cid": cid, "title": title or bvid, "cover": cover, "author": author, "ready_url": ready_url}

    async def public_video(self, client, bvid, page_num=1):
        video = None
        mobile = None
        response = await client.get("https://api.bilibili.com/x/web-interface/view", params={"bvid": bvid})
        if response.status_code == 200:
            payload = response.json()
            if payload.get("code") == 0 and isinstance(payload.get("data"), dict):
                video = payload["data"]

        if video is not None:
            pages = video.get("pages") or []
            idx = min(max(0, page_num - 1), len(pages) - 1) if pages else 0
            cid = pages[idx]["cid"] if pages else video.get("cid")
            title = video.get("title") or bvid
            cover = video.get("pic") or ""
            author = (video.get("owner") or {}).get("name") or ""
            caption = video.get("desc") or title
        else:
            mobile = await self._fetch_mobile_fallback(client, bvid)
            if not mobile or (not mobile["cid"] and not mobile["ready_url"]):
                raise EpisodeUnavailable("B站接口暂时限制了云端访问，请稍后重试。")
            cid = mobile["cid"]
            title = mobile["title"]
            cover = mobile["cover"]
            author = mobile["author"]
            caption = title

        tried = set()
        oversized = False
        if cid:
            # 优先 720P / 480P / 360P，适配 2核2G 轻量带宽，超过上限自动降档
            for quality in (64, 32, 16):
                resp = await client.get("https://api.bilibili.com/x/player/playurl", params={
                    "bvid": bvid, "cid": cid, "qn": quality,
                    "platform": "html5", "fnval": 0, "fnver": 0, "otype": "json",
                })
                if resp.status_code != 200:
                    continue
                parts = (resp.json().get("data") or {}).get("durl") or []
                if len(parts) != 1:
                    continue
                try:
                    playable = await self.pick_source(client, parts[0], tried)
                except FileTooLarge:
                    oversized = True
                    continue
                if playable:
                    info = VideoInfo(video_url=playable, cover_url=cover, title=title, author=VideoAuthor(name=author))
                    info.caption = caption
                    return info

        # 若 playurl 线路不可用，尝试移动端 SSR 直链兜底
        if mobile is None:
            mobile = await self._fetch_mobile_fallback(client, bvid)
        if mobile and mobile.get("ready_url"):
            try:
                playable = await self.probe_mp4(client, mobile["ready_url"])
                if playable:
                    info = VideoInfo(video_url=playable, cover_url=cover, title=title, author=VideoAuthor(name=author))
                    info.caption = caption
                    return info
            except FileTooLarge:
                oversized = True

        if oversized:
            raise EpisodeUnavailable(
                f"该视频超过 {MAX_MEDIA_MB} MB，当前个人服务器带宽经费有限暂不支持保存，后续升级带宽后将支持更大视频。"
            )
        raise EpisodeUnavailable("B站已返回作品信息，但当前播放线路不可用，请稍后重试。")

    async def pick_source(self, client, part, tried):
        if int(part.get("size") or 0) > MAX_BYTES:
            raise FileTooLarge
        for url in [part.get("url"), *(part.get("backup_url") or [])]:
            if url and url not in tried:
                tried.add(url)
                playable = await self.probe_mp4(client, url)
                if playable:
                    return playable

    async def probe_mp4(self, client, url):
        for _ in range(5):
            target = urlsplit(url)
            if target.scheme not in ("http", "https") or not target.netloc.endswith((".bilivideo.com", ".bilivideo.cn")):
                return None
            if target.hostname != target.netloc:
                return None
            url = target._replace(scheme="https").geturl()
            try:
                async with client.stream("GET", url, headers={
                    "Range": "bytes=0-63",
                    "Accept-Encoding": "identity",
                    "User-Agent": "Mozilla/5.0",
                    "Referer": "https://www.bilibili.com/",
                }) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers.get("location", ""))
                        continue
                    span = re.fullmatch(r"bytes 0-(\d+)/(\d+)", response.headers.get("content-range", ""))
                    if response.status_code == 206 and span:
                        if int(span[2]) > MAX_BYTES:
                            raise FileTooLarge
                        prefix = await anext(response.aiter_bytes(12), b"")
                        if prefix[4:8] == b"ftyp":
                            return url
            except httpx.HTTPError:
                pass
            return None

    async def episode(self, client, ep):
        response = await client.get("https://api.bilibili.com/pgc/player/web/playurl",
                                    params={"ep_id": ep, "qn": 32, "fnval": 0})
        if response.status_code in (401, 403, 412, 429):
            raise EpisodeUnavailable("已识别为哔哩哔哩番剧分集。平台暂未允许当前服务访问，请在哔哩哔哩打开原链接观看。")
        response.raise_for_status()
        payload = response.json()
        data = payload.get("result") or {}
        streams = data.get("durl") or []
        if (payload.get("code") != 0 or data.get("is_preview") or data.get("is_drm")
                or len(streams) != 1 or not streams[0].get("url")
                or "mp4" not in str(data.get("format", "")).lower()):
            raise EpisodeUnavailable("已识别为番剧分集，平台未提供可直接保存的完整 MP4。请在哔哩哔哩打开原链接观看。")
        try:
            source = await self.pick_source(client, streams[0], set())
        except FileTooLarge:
            raise EpisodeUnavailable(
                f"该分集超过 {MAX_MEDIA_MB} MB，当前个人服务器带宽经费有限暂不支持保存，后续升级带宽后将支持更大视频。"
            )
        if not source:
            raise EpisodeUnavailable("该分集当前播放线路不可用，请在哔哩哔哩观看。")
        return VideoInfo(video_url=source, cover_url="", title="哔哩哔哩番剧 ep" + ep)
