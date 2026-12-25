"""用户静默登录、黑金权益（早鸟/邀请/激励）、每日/永久额度与接口防刷限流。"""
import hashlib
import hmac
import math
import os
import secrets
import sqlite3
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

BJ_TZ = timezone(timedelta(hours=8))

DAILY_FREE_QUOTA = max(1, int(os.environ.get("DAILY_FREE_QUOTA", "5")))
INVITE_BONUS = max(1, int(os.environ.get("INVITE_BONUS", "5")))
INVITE_VIP_DAYS = max(0, int(os.environ.get("INVITE_VIP_DAYS", "7")))
FEEDBACK_VIP_DAYS = max(1, int(os.environ.get("FEEDBACK_VIP_DAYS", "7")))
EARLY_BIRD_VIP_DAYS = max(0, int(os.environ.get("EARLY_BIRD_VIP_DAYS", "30")))
EARLY_BIRD_UNTIL = os.environ.get("EARLY_BIRD_UNTIL", "2027-01-07").strip()  # 上线一个月内可领取 (YYYY-MM-DD)
VIP_DAILY_FAIR_CAP = max(10, int(os.environ.get("VIP_DAILY_FAIR_CAP", "60")))

AD_REWARD_BONUS = max(1, int(os.environ.get("AD_REWARD_BONUS", "5")))
AD_VIP_HOURS = max(0, int(os.environ.get("AD_VIP_HOURS", "24")))
AD_ENABLED = os.environ.get("AD_ENABLED", "false").lower() in ("1", "true", "yes")
INVITE_ENABLED = os.environ.get("INVITE_ENABLED", "false").lower() in ("1", "true", "yes")

WECHAT_APPID = os.environ.get("WECHAT_APPID", "").strip()
WECHAT_SECRET = os.environ.get("WECHAT_SECRET", "").strip()
TOKEN_SECRET = os.environ.get("SESSION_SECRET", "").encode("utf-8") or hashlib.sha256(
    (WECHAT_SECRET or "haiyong-local-dev-secret").encode("utf-8")
).digest()
DB_PATH = os.environ.get(
    "QUOTA_DB_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "quota.db"),
)


def today_str():
    """按北京时间 (UTC+8) 返回当天日期字符串，确保每日额度仅限当天有效。"""
    return datetime.now(BJ_TZ).strftime("%Y-%m-%d")


def is_early_bird_open():
    if EARLY_BIRD_VIP_DAYS <= 0:
        return False
    if EARLY_BIRD_UNTIL and today_str() > EARLY_BIRD_UNTIL:
        return False
    return True


def sign_token(user_id):
    sig = hmac.new(TOKEN_SECRET, user_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return f"{user_id}.{sig}"


def verify_token(token):
    if not token or "." not in token:
        return None
    user_id, sig = token.rsplit(".", 1)
    if not user_id or len(sig) != 32:
        return None
    expected = hmac.new(TOKEN_SECRET, user_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return user_id if hmac.compare_digest(sig, expected) else None


class RateLimiter:
    """基于滑动窗口的内存限流器（按 IP / 用户维度防刷）。"""

    def __init__(self, limit, window_seconds):
        self.limit = limit
        self.window = window_seconds
        self._hits = defaultdict(deque)

    def allow(self, key):
        now = time.monotonic()
        bucket = self._hits[key]
        cutoff = now - self.window
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.limit:
            return False
        bucket.append(now)
        if len(self._hits) > 10000:
            stale = [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]
            for k in stale[:5000]:
                del self._hits[k]
        return True


class QuotaStore:
    """SQLite 持久化的用户额度、黑金权益与邀请关系存储。

    规则：
    - 早鸟期新用户首次进入自动获赠 EARLY_BIRD_VIP_DAYS 天黑金权益。
    - 黑金权益生效期内：不消耗每日/永久次数、免广告、解锁黑金皮肤；后端仍保留每分钟限频与每日公平使用防刷软上限（VIP_DAILY_FAIR_CAP）。
    - 非黑金期间：每日免费额度每日零点重置（仅限当日有效，不结转）；优先扣当日免费额度，再扣永久额度。
    - 邀请新用户成功后：双方各获 INVITE_VIP_DAYS 天黑金权益 + INVITE_BONUS 次永久额度。
    """

    def __init__(self, path=DB_PATH):
        self.path = path
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                openid TEXT DEFAULT '',
                daily_date TEXT NOT NULL,
                daily_used INTEGER NOT NULL DEFAULT 0,
                vip_used_today INTEGER NOT NULL DEFAULT 0,
                ad_bonus_today INTEGER NOT NULL DEFAULT 0,
                bonus_remaining INTEGER NOT NULL DEFAULT 0,
                vip_until INTEGER NOT NULL DEFAULT 0,
                early_bird_claimed INTEGER NOT NULL DEFAULT 0,
                invited_by TEXT DEFAULT '',
                invited_count INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS recent_deducts (
                user_id TEXT NOT NULL,
                url_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                PRIMARY KEY (user_id, url_hash)
            );
            CREATE TABLE IF NOT EXISTS feedbacks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                content TEXT NOT NULL,
                contact TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                reward_days INTEGER NOT NULL DEFAULT 0,
                reply TEXT DEFAULT '',
                created_at INTEGER NOT NULL,
                reviewed_at INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        # 兼容旧库自动补齐新字段
        cols = {row["name"] for row in self.conn.execute("PRAGMA table_info(users)").fetchall()}
        if "vip_until" not in cols:
            self.conn.execute("ALTER TABLE users ADD COLUMN vip_until INTEGER NOT NULL DEFAULT 0")
        if "vip_used_today" not in cols:
            self.conn.execute("ALTER TABLE users ADD COLUMN vip_used_today INTEGER NOT NULL DEFAULT 0")
        if "early_bird_claimed" not in cols:
            self.conn.execute("ALTER TABLE users ADD COLUMN early_bird_claimed INTEGER NOT NULL DEFAULT 0")
        if "openid" not in cols:
            self.conn.execute("ALTER TABLE users ADD COLUMN openid TEXT DEFAULT ''")
        self.conn.commit()

    def close(self):
        self.conn.close()

    def _refresh_day(self, user_id, today):
        self.conn.execute(
            "UPDATE users SET daily_date = ?, daily_used = 0, vip_used_today = 0, ad_bonus_today = 0 "
            "WHERE user_id = ? AND daily_date != ?",
            (today, user_id, today),
        )

    def _extend_vip(self, current_until, now, seconds):
        if seconds <= 0:
            return current_until
        base = max(int(current_until or 0), now)
        return base + seconds

    def ensure_user(self, user_id, inviter_id="", openid=""):
        today = today_str()
        now = int(time.time())
        cur = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        row = cur.fetchone()
        invite_rewarded = False

        if row is None:
            valid_inviter = ""
            if INVITE_ENABLED and inviter_id and inviter_id != user_id:
                inv = self.conn.execute("SELECT user_id, vip_until FROM users WHERE user_id = ?", (inviter_id,)).fetchone()
                if inv is not None:
                    valid_inviter = inviter_id

            vip_until = 0
            initial_bonus = 0
            if valid_inviter:
                initial_bonus = INVITE_BONUS
                vip_until = self._extend_vip(vip_until, now, INVITE_VIP_DAYS * 86400)

            self.conn.execute(
                """
                INSERT INTO users (
                    user_id, openid, daily_date, daily_used, vip_used_today, ad_bonus_today,
                    bonus_remaining, vip_until, early_bird_claimed, invited_by, invited_count, created_at
                )
                VALUES (?, ?, ?, 0, 0, 0, ?, ?, 0, ?, 0, ?)
                """,
                (user_id, openid or "", today, initial_bonus, vip_until, valid_inviter, now),
            )
            if valid_inviter:
                inv_row = self.conn.execute("SELECT vip_until FROM users WHERE user_id = ?", (valid_inviter,)).fetchone()
                new_inv_vip = self._extend_vip(inv_row["vip_until"], now, INVITE_VIP_DAYS * 86400)
                self.conn.execute(
                    "UPDATE users SET bonus_remaining = bonus_remaining + ?, vip_until = ?, invited_count = invited_count + 1 WHERE user_id = ?",
                    (INVITE_BONUS, new_inv_vip, valid_inviter),
                )
                invite_rewarded = True
            self.conn.commit()
        else:
            changed = False
            if openid and not (row["openid"] or ""):
                self.conn.execute("UPDATE users SET openid = ? WHERE user_id = ?", (openid, user_id))
                changed = True
            if row["daily_date"] != today:
                self._refresh_day(user_id, today)
                changed = True
            if changed:
                self.conn.commit()
        return self.get_status(user_id), invite_rewarded

    def get_openid(self, user_id):
        row = self.conn.execute("SELECT openid FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return (row["openid"] or "") if row else ""

    def claim_early_bird(self, user_id):
        """上线活动期内主动领取 30 天黑金权益（每人限领一次）。"""
        if not is_early_bird_open():
            raise ValueError("早鸟黑金领取活动已结束。")
        self.ensure_user(user_id)
        row = self.conn.execute(
            "SELECT vip_until, early_bird_claimed FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        if int(row["early_bird_claimed"] or 0) == 1:
            return self.get_status(user_id), False
        now = int(time.time())
        new_vip = self._extend_vip(row["vip_until"], now, EARLY_BIRD_VIP_DAYS * 86400)
        self.conn.execute(
            "UPDATE users SET vip_until = ?, early_bird_claimed = 1 WHERE user_id = ?",
            (new_vip, user_id),
        )
        self.conn.commit()
        return self.get_status(user_id), True

    def get_status(self, user_id):
        today = today_str()
        now = int(time.time())
        row = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            self.ensure_user(user_id)
            row = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        elif row["daily_date"] != today:
            self._refresh_day(user_id, today)
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()

        vip_until = int(row["vip_until"] or 0)
        is_vip = vip_until > now
        vip_days_left = math.ceil((vip_until - now) / 86400) if is_vip else 0
        vip_until_str = datetime.fromtimestamp(vip_until, BJ_TZ).strftime("%Y-%m-%d") if is_vip else ""

        daily_total = DAILY_FREE_QUOTA + int(row["ad_bonus_today"])
        daily_remaining = max(0, daily_total - int(row["daily_used"]))
        bonus_remaining = max(0, int(row["bonus_remaining"]))

        early_bird_claimed = bool(int(row["early_bird_claimed"] or 0))
        can_claim_early_bird = is_early_bird_open() and not early_bird_claimed

        return {
            "user_id": user_id,
            "is_vip": is_vip,
            "vip_until": vip_until,
            "vip_until_str": vip_until_str,
            "vip_days_left": vip_days_left,
            "early_bird_days": EARLY_BIRD_VIP_DAYS if is_early_bird_open() else 0,
            "early_bird_until": EARLY_BIRD_UNTIL,
            "early_bird_claimed": early_bird_claimed,
            "can_claim_early_bird": can_claim_early_bird,
            "daily_limit": DAILY_FREE_QUOTA,
            "daily_remaining": daily_remaining,
            "bonus_remaining": bonus_remaining,
            "total_remaining": daily_remaining + bonus_remaining,
            "vip_used_today": int(row["vip_used_today"] or 0),
            "invited_count": int(row["invited_count"]),
            "invite_bonus": INVITE_BONUS,
            "invite_vip_days": INVITE_VIP_DAYS,
            "feedback_vip_days": FEEDBACK_VIP_DAYS,
            "invite_enabled": INVITE_ENABLED,
            "ad_enabled": AD_ENABLED,
            "ad_reward_bonus": AD_REWARD_BONUS,
            "ad_vip_hours": AD_VIP_HOURS,
        }

    def has_recent_deduct(self, user_id, normalized_url):
        url_hash = hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()[:24]
        now = int(time.time())
        row = self.conn.execute(
            "SELECT expires_at FROM recent_deducts WHERE user_id = ? AND url_hash = ?",
            (user_id, url_hash),
        ).fetchone()
        return bool(row and row["expires_at"] > now)

    def can_consume(self, user_id, normalized_url):
        status = self.get_status(user_id)
        if self.has_recent_deduct(user_id, normalized_url):
            return True, status, ""
        if status["is_vip"]:
            if status["vip_used_today"] >= VIP_DAILY_FAIR_CAP:
                return False, status, "VIP_FAIR_CAP"
            return True, status, ""
        if status["total_remaining"] > 0:
            return True, status, ""
        return False, status, "QUOTA_EXCEEDED"

    def consume_after_success(self, user_id, normalized_url):
        """解析成功后扣减：黑金期间仅记入公平防刷计数不扣普通额度；非黑金先扣当日免费再扣永久额度。"""
        url_hash = hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()[:24]
        now = int(time.time())
        if self.has_recent_deduct(user_id, normalized_url):
            return self.get_status(user_id), "cached_free"

        today = today_str()
        self._refresh_day(user_id, today)
        row = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            self.ensure_user(user_id)
            row = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()

        source = "none"
        if int(row["vip_until"] or 0) > now:
            self.conn.execute("UPDATE users SET vip_used_today = vip_used_today + 1 WHERE user_id = ?", (user_id,))
            source = "vip"
        else:
            daily_total = DAILY_FREE_QUOTA + int(row["ad_bonus_today"])
            if int(row["daily_used"]) < daily_total:
                self.conn.execute("UPDATE users SET daily_used = daily_used + 1 WHERE user_id = ?", (user_id,))
                source = "daily"
            elif int(row["bonus_remaining"]) > 0:
                self.conn.execute("UPDATE users SET bonus_remaining = bonus_remaining - 1 WHERE user_id = ?", (user_id,))
                source = "bonus"

        self.conn.execute(
            "INSERT OR REPLACE INTO recent_deducts (user_id, url_hash, expires_at) VALUES (?, ?, ?)",
            (user_id, url_hash, now + 600),
        )
        self.conn.execute("DELETE FROM recent_deducts WHERE expires_at <= ?", (now,))
        self.conn.commit()
        return self.get_status(user_id), source

    def grant_ad_reward(self, user_id):
        """激励视频广告观看完成后：赠送 24 小时黑金体验 + 当日额外额度。"""
        today = today_str()
        now = int(time.time())
        self.ensure_user(user_id)
        self._refresh_day(user_id, today)
        row = self.conn.execute("SELECT vip_until FROM users WHERE user_id = ?", (user_id,)).fetchone()
        new_vip = self._extend_vip(row["vip_until"], now, AD_VIP_HOURS * 3600)
        self.conn.execute(
            "UPDATE users SET ad_bonus_today = ad_bonus_today + ?, vip_until = ? WHERE user_id = ?",
            (AD_REWARD_BONUS, new_vip, user_id),
        )
        self.conn.commit()
        return self.get_status(user_id)

    def submit_feedback(self, user_id, kind, content, contact=""):
        kind = "bug" if kind == "bug" else "idea"
        content = str(content or "").strip()
        contact = str(contact or "").strip()[:80]
        if len(content) < 5 or len(content) > 500:
            raise ValueError("反馈内容请控制在 5 到 500 字之间。")
        self.ensure_user(user_id)
        now = int(time.time())
        cur = self.conn.execute(
            "INSERT INTO feedbacks (user_id, kind, content, contact, status, reward_days, reply, created_at, reviewed_at) "
            "VALUES (?, ?, ?, ?, 'pending', 0, '', ?, 0)",
            (user_id, kind, content, contact, now),
        )
        self.conn.commit()
        return self._format_feedback(
            self.conn.execute("SELECT * FROM feedbacks WHERE id = ?", (cur.lastrowid,)).fetchone()
        )

    def _format_feedback(self, row):
        return {
            "id": int(row["id"]),
            "user_id": row["user_id"],
            "kind": row["kind"],
            "content": row["content"],
            "contact": row["contact"] or "",
            "status": row["status"],
            "reward_days": int(row["reward_days"] or 0),
            "reply": row["reply"] or "",
            "created_at": datetime.fromtimestamp(int(row["created_at"]), BJ_TZ).strftime("%m-%d %H:%M"),
        }

    def list_user_feedbacks(self, user_id, limit=20):
        rows = self.conn.execute(
            "SELECT * FROM feedbacks WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [self._format_feedback(r) for r in rows]

    def list_all_feedbacks(self, limit=100):
        rows = self.conn.execute(
            "SELECT * FROM feedbacks ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [self._format_feedback(r) for r in rows]

    def review_feedback(self, feedback_id, action, reply="", days=None):
        row = self.conn.execute("SELECT * FROM feedbacks WHERE id = ?", (feedback_id,)).fetchone()
        if row is None:
            raise ValueError("未找到该反馈记录。")
        now = int(time.time())
        reply_text = str(reply or "").strip()[:200]
        if action == "adopt":
            if row["status"] == "adopted":
                return self._format_feedback(row), False
            grant_days = FEEDBACK_VIP_DAYS if days is None else max(1, int(days))
            self.ensure_user(row["user_id"])
            u = self.conn.execute("SELECT vip_until FROM users WHERE user_id = ?", (row["user_id"],)).fetchone()
            new_vip = self._extend_vip(u["vip_until"], now, grant_days * 86400)
            self.conn.execute("UPDATE users SET vip_until = ? WHERE user_id = ?", (new_vip, row["user_id"]))
            self.conn.execute(
                "UPDATE feedbacks SET status = 'adopted', reward_days = ?, reply = ?, reviewed_at = ? WHERE id = ?",
                (grant_days, reply_text, now, feedback_id),
            )
            self.conn.commit()
            updated = self.conn.execute("SELECT * FROM feedbacks WHERE id = ?", (feedback_id,)).fetchone()
            return self._format_feedback(updated), True
        else:
            self.conn.execute(
                "UPDATE feedbacks SET status = 'closed', reply = ?, reviewed_at = ? WHERE id = ?",
                (reply_text, now, feedback_id),
            )
            self.conn.commit()
            updated = self.conn.execute("SELECT * FROM feedbacks WHERE id = ?", (feedback_id,)).fetchone()
            return self._format_feedback(updated), False


_ACCESS_TOKEN_CACHE = {"token": "", "expires_at": 0.0}


async def get_wechat_access_token(http_client):
    """获取并缓存微信小程序接口调用凭据 access_token。"""
    if not (WECHAT_APPID and WECHAT_SECRET):
        return ""
    now = time.monotonic()
    if _ACCESS_TOKEN_CACHE["token"] and _ACCESS_TOKEN_CACHE["expires_at"] > now:
        return _ACCESS_TOKEN_CACHE["token"]
    res = await http_client.get(
        "https://api.weixin.qq.com/cgi-bin/token",
        params={
            "grant_type": "client_credential",
            "appid": WECHAT_APPID,
            "secret": WECHAT_SECRET,
        },
        timeout=10,
    )
    data = res.json()
    token = data.get("access_token") or ""
    if not token:
        raise ValueError(data.get("errmsg") or "获取微信 access_token 失败")
    expires_in = max(300, int(data.get("expires_in") or 7200))
    _ACCESS_TOKEN_CACHE["token"] = token
    _ACCESS_TOKEN_CACHE["expires_at"] = now + expires_in - 300
    return token


async def check_msg_security(http_client, content, openid="", scene=2):
    """调用微信官方内容安全接口 wxa/msg_sec_check (v2) 检测用户自定义文本。

    返回 (passed: bool, detail: dict)。
    未配置 WECHAT_SECRET 的本地开发模式直接放行。
    """
    text = str(content or "").strip()
    if not text or not (WECHAT_APPID and WECHAT_SECRET):
        return True, {"suggest": "pass", "mode": "local_skip"}
    if not openid:
        return False, {"suggest": "risky", "reason": "missing_openid"}
    token = await get_wechat_access_token(http_client)
    res = await http_client.post(
        "https://api.weixin.qq.com/wxa/msg_sec_check",
        params={"access_token": token},
        json={
            "content": text,
            "version": 2,
            "scene": int(scene),
            "openid": openid,
        },
        timeout=10,
    )
    data = res.json()
    print(f"[msgSecCheck] errcode={data.get('errcode')} result={data.get('result')} trace_id={data.get('trace_id')}", flush=True)
    if data.get("errcode") == 40001:
        # access_token 失效时强制刷新重试一次
        _ACCESS_TOKEN_CACHE["token"] = ""
        _ACCESS_TOKEN_CACHE["expires_at"] = 0.0
        token = await get_wechat_access_token(http_client)
        res = await http_client.post(
            "https://api.weixin.qq.com/wxa/msg_sec_check",
            params={"access_token": token},
            json={"content": text, "version": 2, "scene": int(scene), "openid": openid},
            timeout=10,
        )
        data = res.json()
        print(f"[msgSecCheck retry] errcode={data.get('errcode')} result={data.get('result')} trace_id={data.get('trace_id')}", flush=True)
    if data.get("errcode") != 0:
        return False, data
    suggest = (data.get("result") or {}).get("suggest", "")
    return suggest == "pass", data


async def exchange_wechat_code(http_client, code, fallback_device_id=""):
    """通过 wx.login 的 code 换取微信 OpenID；返回 (user_id, raw_openid)。"""
    if WECHAT_APPID and WECHAT_SECRET and code:
        res = await http_client.get(
            "https://api.weixin.qq.com/sns/jscode2session",
            params={
                "appid": WECHAT_APPID,
                "secret": WECHAT_SECRET,
                "js_code": code,
                "grant_type": "authorization_code",
            },
            timeout=10,
        )
        data = res.json()
        openid = data.get("openid")
        if not openid:
            raise ValueError(data.get("errmsg") or "微信登录凭证无效")
        return "wx_" + hashlib.sha256(openid.encode("utf-8")).hexdigest()[:20], openid

    seed = (fallback_device_id or code or secrets.token_hex(8)).strip()[:64]
    return "dev_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:20], ""
