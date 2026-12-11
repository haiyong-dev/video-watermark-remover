"""从抖音公开嵌入播放器读取当前作品。"""
import asyncio
import os
import re
from urllib.parse import urlsplit

import httpx
from parse_video_py.parser.base import ImgInfo, VideoAuthor, VideoInfo
from playwright.async_api import async_playwright
from playwright.async_api import Error as BrowserError


async def work_type_and_id(url):
    path = urlsplit(url).path
    if urlsplit(url).hostname == "v.douyin.com":
        async with httpx.AsyncClient(timeout=6) as client:
            response = await client.get(url, follow_redirects=False)
            target = urlsplit(response.headers.get("location", ""))
            if target.hostname not in ("www.douyin.com", "www.iesdouyin.com"):
                raise ValueError("作品短链接已失效")
            path = target.path
    match = re.fullmatch(r"/(?:share/)?(video|note)/(\d+)/?", path)
    if not match:
        raise ValueError("无法识别作品链接")
    return match.groups()


async def read_gallery(page, player_url, work_id):
    def is_detail(response):
        url = urlsplit(response.url)
        return (url.hostname == "www.douyin.com" and url.path == "/aweme/v1/web/aweme/detail/"
                and response.status == 200)

    async with page.expect_response(is_detail, timeout=12000) as pending:
        await page.goto(player_url, wait_until="domcontentloaded", timeout=12000)
    detail = (await (await pending.value).json()).get("aweme_detail") or {}
    if str(detail.get("aweme_id")) != work_id or not detail.get("images"):
        raise ValueError("播放器未返回当前图集")
    images = []
    for item in detail["images"]:
        urls = [url for url in item.get("url_list", []) if isinstance(url, str) and url.startswith("https://")]
        if not urls:
            raise ValueError("图集中有图片缺少预览地址")
        jpeg = next((url for url in urls if urlsplit(url).path.lower().endswith((".jpg", ".jpeg"))), None)
        images.append(ImgInfo(url=jpeg or urls[0]))
    return VideoInfo(video_url="", images=images, cover_url=images[0].url, title=detail.get("desc", ""),
                     author=VideoAuthor(name=(detail.get("author") or {}).get("nickname", "")))


async def browser_context(app):
    async with async_playwright() as playwright:
        app["chromium"] = playwright.chromium
        app["browser_lock"] = asyncio.Lock()
        app["player_slots"] = asyncio.Semaphore(2)
        app["browser_state"] = {}
        yield
        browser = app["browser_state"].get("browser")
        if browser and browser.is_connected():
            await browser.close()


async def get_browser(app):
    async with app["browser_lock"]:
        browser = app["browser_state"].get("browser")
        if not browser or not browser.is_connected():
            try:
                browser = await app["chromium"].launch(channel=os.getenv("CHROME_CHANNEL", "chrome"))
            except BrowserError:
                browser = await app["chromium"].launch()
            app["browser_state"]["browser"] = browser
        return browser


async def from_public_player(app, url):
    kind, work_id = await work_type_and_id(url)
    player_url = "https://open.douyin.com/player/video?vid=" + work_id + "&autoplay=0"
    async with app["player_slots"]:
        browser = await get_browser(app)
        page = await browser.new_page(locale="zh-CN")
        try:
            if kind == "note":
                return await read_gallery(page, player_url, work_id)
            details = []
            def remember_detail(response):
                endpoint = urlsplit(response.url)
                if endpoint.hostname == "www.douyin.com" and endpoint.path == "/aweme/v1/web/aweme/detail/" and response.ok:
                    details.append(response)
            page.on("response", remember_detail)
            await page.goto(player_url, wait_until="domcontentloaded", timeout=12000)
            await page.wait_for_function(
                r"""() => { const v = document.querySelector('video');
                return v && /^https:\/\//.test(v.currentSrc) && v.readyState >= 1 }""",
                timeout=9000)
            source = await page.locator("video").first.evaluate("v => v.currentSrc")
            lines = (await page.locator("body").inner_text()).splitlines()
            author_at = next((i for i, line in enumerate(lines) if line.startswith("@")), None)
            author = lines[author_at][1:] if author_at is not None else ""
            title = lines[author_at + 1] if author_at is not None and author_at + 1 < len(lines) else ""
            poster = await page.locator("video").first.evaluate("v => v.poster")
            if not poster.startswith("https://") and details:
                try:
                    detail = (await details[-1].json()).get("aweme_detail") or {}
                    if str(detail.get("aweme_id")) == work_id:
                        cover = (detail.get("video") or {}).get("cover") or {}
                        poster = next(iter(cover.get("url_list") or []), "")
                except (ValueError, BrowserError):
                    pass
            return VideoInfo(video_url=source, title=title, cover_url=poster, author=VideoAuthor(name=author))
        finally:
            await page.close()
