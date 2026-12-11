"""解析小红书公开的手机分享页（提取无水印原图与视频）。"""
import json
import re
from urllib.parse import urljoin, urlsplit

import httpx
from parse_video_py.parser.base import ImgInfo, VideoAuthor, VideoInfo
from parse_video_py.parser.redbook import RedBook


MOBILE_AGENT = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1")
NOTE_PATH = r"/(?:explore|discovery/item)/([a-fA-F0-9]+)/?"
SHORT_PATH = r"/(?:[a-z]/)?[\w-]+/?"


def clean_image_url(im):
    """构造无水印的小红书原图地址，避开 !h5_1080jpg 等带中间“小红书”水印的样式后缀。"""
    if not isinstance(im, dict):
        return ""
    raw = im.get("url") or im.get("urlDefault") or ""
    key = (im.get("fileId") or im.get("traceId") or "").strip().lstrip("/")
    if not key and raw:
        path = urlsplit(raw).path.lstrip("/")
        m = re.search(r"(spectrum/[^!?]+|notes_pre_post/[^!?]+|[^/!?]+)(?:!|$)", path)
        if m:
            key = m.group(1).lstrip("/")
    if key and not re.search(r"\s", key):
        return f"https://ci.xiaohongshu.com/{key}?imageView2/2/w/0/format/jpg"
    return raw


def read_mobile_note(html):
    for name, path in (
        ("__SETUP_SERVER_STATE__", ("LAUNCHER_SSR_STORE_PAGE_DATA", "noteData")),
        ("__INITIAL_STATE__", ("noteData", "data", "noteData")),
    ):
        match = re.search(r"window\." + name + r"\s*=\s*", html)
        if match:
            try:
                value, _ = json.JSONDecoder().raw_decode(html, match.end())
                for key in path:
                    value = value[key]
                if isinstance(value, dict) and value.get("noteId"):
                    return value
            except (ValueError, TypeError, KeyError):
                continue
    return None


class RedBookShare(RedBook):
    async def parse_share_url(self, share_url):
        url = share_url
        async with httpx.AsyncClient(headers={"User-Agent": MOBILE_AGENT}) as client:
            for _ in range(5):
                target = urlsplit(url)
                pattern = NOTE_PATH if target.netloc == "www.xiaohongshu.com" else SHORT_PATH
                if (target.scheme != "https" or target.netloc not in
                        ("www.xiaohongshu.com", "xhslink.cn", "xhslink.com")
                        or not re.fullmatch(pattern, target.path, re.ASCII)):
                    raise ValueError("未跳转到公开笔记页")
                response = await client.get(url)
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                response.raise_for_status()
                break
            else:
                raise ValueError("分享链接跳转次数过多")
        note = read_mobile_note(response.text)
        if note is None:
            # 兼容仍使用桌面版数据结构的旧分享页。
            return await super().parse_share_url(url)
        if target.netloc == "www.xiaohongshu.com" and note["noteId"] != target.path.rstrip("/").split("/")[-1]:
            raise ValueError("分享页返回的笔记与链接不符")

        video = (note.get("video") or {}).get("media") or {}
        tracks = (video.get("stream") or {}).get("h264") or []
        source = next((track["masterUrl"] for track in tracks if track.get("masterUrl")
                       and track.get("format", "mp4") == "mp4"), "")
        if note.get("type") == "video" and not source:
            raise ValueError("视频笔记未提供可播放的 MP4")
        images = [] if source else [ImgInfo(url=u) for im in note.get("imageList", []) if (u := clean_image_url(im))]
        user = note.get("user") or {}
        first_image = next(iter(note.get("imageList") or []), {})
        info = VideoInfo(
            video_url=source,
            images=images,
            cover_url=clean_image_url(first_image),
            title=note.get("title") or note.get("desc") or "小红书作品",
            author=VideoAuthor(name=user.get("nickName") or user.get("nickname") or ""),
        )
        info.caption = note.get("desc") or info.title
        return info
