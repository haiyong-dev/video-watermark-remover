"""海拥小程序的分享链接解析、额度防刷与媒体转发服务。"""
import argparse
import asyncio
import html
import os
import re
import secrets
import time
from collections import OrderedDict
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
from aiohttp import web
from bilibili_share import BILI_PATH, BiliShare, EpisodeUnavailable
from douyin_player import browser_context, from_public_player
from media_limits import MAX_BYTES, MAX_MEDIA_MB
from parse_video_py.parser.douyin import DouYin
from parse_video_py.parser.kuaishou import KuaiShou
from quota import (
    AD_ENABLED,
    QuotaStore,
    RateLimiter,
    WECHAT_APPID,
    WECHAT_SECRET,
    check_msg_security,
    exchange_wechat_code,
    sign_token,
    verify_token,
)
from redbook_share import NOTE_PATH, SHORT_PATH, RedBookShare

URL_CACHE_TTL = max(60, int(os.environ.get("URL_CACHE_TTL", "600")))
ADMIN_KEY = os.environ.get("ADMIN_KEY", "").strip()

# 只接受作品页路径，分享文案中的跟踪参数无需交给短链接跳转服务。
ROUTES = {
    "v.douyin.com": (r"/[\w-]+/?", DouYin, "抖音"),
    "www.douyin.com": (r"/(?:video|note)/\d+/?", DouYin, "抖音"),
    "www.iesdouyin.com": (r"/share/(?:video|note)/\d+/?", DouYin, "抖音"),
    "v.kuaishou.com": (r"/[\w-]+/?", KuaiShou, "快手"),
    "xhslink.cn": (SHORT_PATH, RedBookShare, "小红书"),
    "xhslink.com": (SHORT_PATH, RedBookShare, "小红书"),
    "www.xiaohongshu.com": (NOTE_PATH, RedBookShare, "小红书"),
    "b23.tv": (r"/[\w-]+/?", BiliShare, "哔哩哔哩"),
    "www.bilibili.com": (BILI_PATH, BiliShare, "哔哩哔哩"),
    "m.bilibili.com": (BILI_PATH, BiliShare, "哔哩哔哩"),
}
CDNS = (
    "douyinvod.com", "douyinpic.com", "douyin.com", "byteimg.com", "bytecdn.cn",
    "amemv.com", "kwimgs.com", "kwaicdn.com", "gifshow.com", "yximgs.com",
    "xhscdn.com", "xiaohongshu.com", "bilivideo.com", "bilivideo.cn", "hdslb.com",
)
REFERERS = {
    "抖音": "https://www.douyin.com/",
    "快手": "https://www.kuaishou.com/",
    "小红书": "https://www.xiaohongshu.com/",
    "哔哩哔哩": "https://www.bilibili.com/",
}


def error(message, status, **extra):
    payload = {"message": message}
    payload.update(extra)
    return web.json_response(payload, status=status)


def client_ip(request):
    forwarded = request.headers.get("X-Real-IP") or request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote or "unknown"


def resolve_user(request):
    token = request.headers.get("X-Session-Token", "").strip()
    uid = verify_token(token)
    if uid:
        return uid
    return "ip_" + client_ip(request)


def classify(link):
    if not isinstance(link, str) or len(link) > 4096:
        raise ValueError
    u = urlsplit(link)
    if u.scheme not in ("https", "http") or u.netloc not in ROUTES:
        raise ValueError
    pattern, parser, platform = ROUTES[u.netloc]
    if not re.fullmatch(pattern, u.path, re.ASCII):
        raise ValueError
    query = u.query if u.netloc == "www.xiaohongshu.com" else ""
    return urlunsplit(("https", u.netloc, u.path, query, "")), parser, platform


def media_url(url):
    u = urlsplit(url)
    host = u.hostname or ""
    if u.scheme not in ("http", "https") or host != u.netloc:
        raise ValueError
    if not any(host == domain or host.endswith("." + domain) for domain in CDNS):
        raise ValueError
    return u._replace(scheme="https", fragment="").geturl()


async def login(request):
    ip = client_ip(request)
    if not request.app["login_ip_limit"].allow(ip):
        return error("请求过于频繁，请稍后再试。", 429)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}
    code = str(body.get("code") or "").strip()
    inviter_id = str(body.get("inviter_id") or "").strip()[:48]
    device_id = str(body.get("device_id") or "").strip()[:64]
    try:
        user_id, raw_openid = await exchange_wechat_code(request.app["client"], code, device_id)
    except Exception as exc:
        return error(str(exc) or "静默登录失败，请稍后重试。", 400)
    quota, invite_rewarded = request.app["quota"].ensure_user(user_id, inviter_id=inviter_id, openid=raw_openid)
    return web.json_response({
        "token": sign_token(user_id),
        "quota": quota,
        "invite_rewarded": invite_rewarded,
    })


async def claim_early_bird(request):
    user_id = resolve_user(request)
    try:
        quota, claimed = request.app["quota"].claim_early_bird(user_id)
    except ValueError as exc:
        return error(str(exc), 410)
    return web.json_response({"quota": quota, "claimed": claimed})


async def get_quota(request):
    user_id = resolve_user(request)
    quota = request.app["quota"].get_status(user_id)
    return web.json_response({"quota": quota})


async def ad_reward(request):
    if not AD_ENABLED:
        return error("广告激励功能暂未开启。", 403)
    user_id = resolve_user(request)
    if not request.app["ad_user_limit"].allow(user_id):
        return error("操作过于频繁，请稍后再试。", 429)
    quota = request.app["quota"].grant_ad_reward(user_id)
    return web.json_response({"quota": quota})


async def feedback_list(request):
    user_id = resolve_user(request)
    items = request.app["quota"].list_user_feedbacks(user_id)
    return web.json_response({"items": items})


async def feedback_submit(request):
    user_id = resolve_user(request)
    if not request.app["feedback_user_limit"].allow(user_id):
        return error("提交过于频繁，请稍后再试。", 429)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        return error("无效的请求内容。", 400)
    content = str(body.get("content") or "").strip()
    contact = str(body.get("contact") or "").strip()[:80]
    if len(content) < 5 or len(content) > 500:
        return error("反馈内容请控制在 5 到 500 字之间。", 400)

    # 微信官方内容安全检测 msgSecCheck (v2)
    if WECHAT_APPID and WECHAT_SECRET:
        openid = request.app["quota"].get_openid(user_id)
        if not openid:
            return error("安全校验会话已更新，请重新提交。", 401, code="RELOGIN_REQUIRED")
        combined = f"{content}\n{contact}" if contact else content
        try:
            passed, _ = await check_msg_security(request.app["client"], combined, openid=openid, scene=2)
        except Exception:
            return error("内容安全校验服务暂不可用，请稍后重试。", 503)
        if not passed:
            return error("反馈内容包含敏感或违规信息，请修改后重新提交。", 400, code="CONTENT_RISKY")

    try:
        item = request.app["quota"].submit_feedback(
            user_id,
            body.get("kind", "idea"),
            content,
            contact,
        )
    except ValueError as exc:
        return error(str(exc), 400)
    return web.json_response({"item": item})


def _check_admin(request):
    if not ADMIN_KEY:
        return False
    provided = request.headers.get("X-Admin-Key") or request.query.get("key", "")
    return bool(provided) and secrets.compare_digest(provided, ADMIN_KEY)


async def admin_feedback_page(request):
    if not _check_admin(request):
        return error("未授权访问（请配置并携带 ADMIN_KEY）。", 403)
    items = request.app["quota"].list_all_feedbacks(100)
    key_esc = html.escape(request.query.get("key", ""))
    cards = []
    for it in items:
        badge = "待审核" if it["status"] == "pending" else (f"已采纳 +{it['reward_days']}天" if it["status"] == "adopted" else "已关闭")
        kind_label = "Bug" if it["kind"] == "bug" else "建议"
        actions = ""
        if it["status"] != "adopted":
            actions = (
                f'<form method="post" action="feedback/{it["id"]}/review?key={key_esc}" style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">'
                f'<input name="reply" placeholder="回复用户（选填）" value="{html.escape(it["reply"])}" style="flex:1;min-width:180px;padding:6px 10px;border:1px solid #334155;border-radius:6px;background:#0f172a;color:#f8fafc"/>'
                f'<button name="action" value="adopt" style="padding:6px 14px;border:0;border-radius:6px;background:#e5c78b;color:#16130e;font-weight:700;cursor:pointer">采纳并送 7 天黑金</button>'
                f'<button name="action" value="close" style="padding:6px 12px;border:0;border-radius:6px;background:#334155;color:#e2e8f0;cursor:pointer">关闭</button>'
                f"</form>"
            )
        cards.append(
            f'<div style="background:#14161d;border:1px solid #262936;border-radius:12px;padding:16px;margin-bottom:12px">'
            f'<div style="font-size:13px;color:#94a3b8">#{it["id"]} · [{kind_label}] · {html.escape(it["user_id"])} · {it["created_at"]} · <b style="color:#e5c78b">{badge}</b></div>'
            f'<div style="margin:8px 0;font-size:15px;white-space:pre-wrap;color:#f8fafc">{html.escape(it["content"])}</div>'
            + (f'<div style="font-size:13px;color:#93c5fd">联系：{html.escape(it["contact"])}</div>' if it["contact"] else "")
            + (f'<div style="font-size:13px;color:#86efac;margin-top:4px">回复：{html.escape(it["reply"])}</div>' if it["reply"] else "")
            + actions
            + "</div>"
        )
    page = (
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>海拥反馈审核台</title></head>"
        "<body style='background:#0b0d12;color:#f8fafc;font-family:system-ui,sans-serif;max-width:760px;margin:24px auto;padding:0 16px'>"
        "<h2 style='color:#f3dfb4'>海拥反馈审核台（采纳即送 7 天黑金）</h2>"
        + ("".join(cards) if cards else "<p style='color:#94a3b8'>暂无反馈记录</p>")
        + "</body></html>"
    )
    return web.Response(text=page, content_type="text/html")


async def admin_feedback_review(request):
    if not _check_admin(request):
        return error("未授权访问。", 403)
    fid = int(request.match_info["id"])
    if request.content_type == "application/json":
        body = await request.json()
        action = body.get("action", "adopt")
        reply = body.get("reply", "")
        days = body.get("days")
        item, rewarded = request.app["quota"].review_feedback(fid, action, reply=reply, days=days)
        return web.json_response({"item": item, "rewarded": rewarded})
    form = await request.post()
    request.app["quota"].review_feedback(fid, form.get("action", "adopt"), reply=form.get("reply", ""))
    key = request.query.get("key", "")
    raise web.HTTPFound(f"../../feedback?key={key}")


def _register_media_tokens(app, parsed):
    cache = app["media"]
    kind = parsed["kind"]
    platform = parsed["platform"]
    sources = parsed["sources"]
    cover_source = parsed["cover_source"]

    paths = []
    for source in sources:
        token = secrets.token_urlsafe(24)
        cache[token] = (time.monotonic() + 1800, source, platform, kind)
        paths.append("/media/" + token + (".mp4" if kind == "video" else ".jpg"))

    cover = paths[0] if kind == "image" else ""
    if cover_source:
        if cover_source in sources and kind == "image":
            cover = paths[sources.index(cover_source)]
        else:
            token = secrets.token_urlsafe(24)
            cache[token] = (time.monotonic() + 1800, cover_source, platform, "image")
            cover = "/media/" + token + ".jpg"

    while len(cache) > 2000:
        cache.popitem(last=False)
    return paths, cover


async def parse(request):
    ip = client_ip(request)
    user_id = resolve_user(request)

    if not request.app["parse_ip_limit"].allow(ip) or not request.app["parse_user_limit"].allow(user_id):
        return error("操作过于频繁，请稍后再试。", 429)

    try:
        body = await request.json()
        url, parser, platform = classify(body.get("link") if isinstance(body, dict) else None)
    except (ValueError, UnicodeError):
        return error("请粘贴抖音、快手、小红书或哔哩哔哩的作品分享链接。", 400)

    # 校验剩余额度 / 黑金公平防刷软上限（10 分钟内本人重复解析同链接不扣费）
    allowed, current_quota, reason = request.app["quota"].can_consume(user_id, url)
    if not allowed:
        if reason == "VIP_FAIR_CAP":
            return error("今日解析次数已达安全保护上限，请明天再来。", 429, code="VIP_FAIR_CAP", quota=current_quota)
        return error("今日免费解析次数已用完，明天零点自动重置。", 402, code="QUOTA_EXCEEDED", quota=current_quota)

    # 优先命中同链接短时解析缓存（10 分钟），避免重复抓取与拉起浏览器
    url_cache = request.app["url_cache"]
    cached_entry = url_cache.get(url)
    now = time.monotonic()
    if cached_entry and cached_entry[0] > now:
        parsed = cached_entry[1]
    else:
        if request.app["slots"].locked():
            return error("当前解析人数较多，请稍后重试。", 429)
        async with request.app["slots"]:
            try:
                if parser is DouYin:
                    try:
                        info = await asyncio.wait_for(parser().parse_share_url(url), 6)
                    except Exception:
                        info = await asyncio.wait_for(from_public_player(request.app, url), 24)
                else:
                    info = await asyncio.wait_for(parser().parse_share_url(url), 25)
                kind = "video" if info.video_url else "image"
                urls = [info.video_url] if info.video_url else [i.url for i in info.images]
                sources = [media_url(source) for source in urls]
                if not sources or len(sources) > 100:
                    raise ValueError
                cover_source = ""
                if info.cover_url:
                    try:
                        cover_source = media_url(info.cover_url)
                    except ValueError:
                        cover_source = ""
                parsed = {
                    "kind": kind,
                    "sources": sources,
                    "cover_source": cover_source,
                    "title": info.title or platform + "作品",
                    "caption": getattr(info, "caption", info.title),
                    "platform": platform,
                    "author": getattr(info.author, "name", ""),
                }
                url_cache[url] = (now + URL_CACHE_TTL, parsed)
                while len(url_cache) > 500:
                    url_cache.popitem(last=False)
            except EpisodeUnavailable as exc:
                return error(str(exc), 422)
            except asyncio.TimeoutError:
                return error("平台响应超时，请稍后重新解析。", 504)
            except Exception:
                return error("平台未返回可用作品。请确认作品公开，并重新复制分享链接。", 422)

    paths, cover = _register_media_tokens(request.app, parsed)
    updated_quota, deducted_from = request.app["quota"].consume_after_success(user_id, url)
    return web.json_response({
        "kind": parsed["kind"],
        "items": paths,
        "direct_items": parsed["sources"],
        "title": parsed["title"],
        "caption": parsed["caption"],
        "cover": cover,
        "direct_cover": parsed["cover_source"],
        "platform": parsed["platform"],
        "author": parsed["author"],
        "quota": updated_quota,
        "deducted_from": deducted_from,
    })


async def relay(request):
    ip = client_ip(request)
    if not request.app["media_ip_limit"].allow(ip):
        return error("下载请求过于频繁，请稍后重试。", 429)

    token = request.match_info["name"].split(".")[0]
    item = request.app["media"].get(token)
    if not item or item[0] <= time.monotonic():
        return error("预览已过期，请重新解析。", 410)
    _, url, platform, kind = item
    headers = {"Referer": REFERERS[platform], "User-Agent": "Mozilla/5.0", "Accept-Encoding": "identity"}
    if "Range" in request.headers:
        span = request.headers["Range"]
        if not re.fullmatch(r"bytes=(?:\d+-\d*|-\d+)", span):
            return error("无效的读取范围。", 416)
        headers["Range"] = span
    client = request.app["client"]
    try:
        for _ in range(5):
            async with client.stream(request.method, url, headers=headers) as remote:
                if remote.is_redirect:
                    url = media_url(urljoin(url, remote.headers["location"]))
                    continue
                if remote.status_code not in (200, 206):
                    return error("媒体暂不可用，请重新解析。", 502)
                media_type = remote.headers.get("content-type", "").lower().split(";")[0]
                if not (media_type.startswith(kind + "/") or media_type in ("application/octet-stream", "binary/octet-stream")):
                    return error("平台未返回有效媒体。", 502)
                if int(remote.headers.get("content-length", 0)) > MAX_BYTES:
                    return error(
                        f"作品超过 {MAX_MEDIA_MB} MB，当前个人服务器带宽经费有限暂不支持保存，后续升级带宽后将支持更大视频。",
                        413,
                    )
                outgoing = {k: remote.headers[k] for k in ("content-type", "content-length", "content-range", "accept-ranges") if k in remote.headers}
                response = web.StreamResponse(status=remote.status_code, headers=outgoing)
                await response.prepare(request)
                if request.method != "HEAD":
                    total = 0
                    async for chunk in remote.aiter_raw(65536):
                        total += len(chunk)
                        if total > MAX_BYTES:
                            request.transport.close()
                            return response
                        await response.write(chunk)
                await response.write_eof()
                return response
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    return error("媒体连接失败，请重试。", 502)


async def client_context(app):
    async with httpx.AsyncClient(timeout=20) as client:
        app["client"] = client
        yield


async def quota_context(app):
    store = QuotaStore()
    app["quota"] = store
    try:
        yield
    finally:
        store.close()


def create_app():
    app = web.Application(client_max_size=16384)
    app["media"] = OrderedDict()
    app["url_cache"] = OrderedDict()
    app["slots"] = asyncio.Semaphore(8)
    app["login_ip_limit"] = RateLimiter(limit=20, window_seconds=60)
    app["parse_user_limit"] = RateLimiter(limit=5, window_seconds=60)
    app["parse_ip_limit"] = RateLimiter(limit=15, window_seconds=60)
    app["media_ip_limit"] = RateLimiter(limit=45, window_seconds=60)
    app["ad_user_limit"] = RateLimiter(limit=6, window_seconds=60)
    app["feedback_user_limit"] = RateLimiter(limit=5, window_seconds=3600)
    app.cleanup_ctx.append(client_context)
    app.cleanup_ctx.append(quota_context)
    app.cleanup_ctx.append(browser_context)
    app.router.add_post("/api/login", login)
    app.router.add_post("/api/claim-early-bird", claim_early_bird)
    app.router.add_get("/api/quota", get_quota)
    app.router.add_post("/api/ad-reward", ad_reward)
    app.router.add_get("/api/feedback", feedback_list)
    app.router.add_post("/api/feedback", feedback_submit)
    app.router.add_get("/admin/feedback", admin_feedback_page)
    app.router.add_post("/admin/feedback/{id}/review", admin_feedback_review)
    app.router.add_post("/api/parse", parse)
    app.router.add_get("/media/{name}", relay)
    return app


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--host", default="127.0.0.1")
    args.add_argument("--port", type=int, default=8787)
    options = args.parse_args()
    web.run_app(create_app(), host=options.host, port=options.port, access_log=None)
