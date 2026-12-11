"""黑金权益（早鸟/邀请/公平防刷）、每日/永久额度、次日重置与限流器单元测试。"""
import os
import tempfile
import unittest
from unittest.mock import patch

import quota as q


class QuotaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
        self.tmp.close()
        self.store = q.QuotaStore(self.tmp.name)

    def tearDown(self):
        self.store.close()
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def test_early_bird_claim_and_fair_cap(self):
        with patch.object(q, "EARLY_BIRD_VIP_DAYS", 30), \
             patch.object(q, "EARLY_BIRD_UNTIL", "2027-01-07"), \
             patch.object(q, "VIP_DAILY_FAIR_CAP", 3), \
             patch.object(q, "today_str", return_value="2026-12-07"):
            st, rewarded = self.store.ensure_user("vip_u1")
            self.assertFalse(rewarded)
            self.assertFalse(st["is_vip"])
            self.assertTrue(st["can_claim_early_bird"])

            # 主动领取 30 天黑金权益
            st, claimed = self.store.claim_early_bird("vip_u1")
            self.assertTrue(claimed)
            self.assertTrue(st["is_vip"])
            self.assertEqual(st["vip_days_left"], 30)
            self.assertFalse(st["can_claim_early_bird"])

            # 重复领取返回 claimed=False 且不叠加天数
            st2, claimed2 = self.store.claim_early_bird("vip_u1")
            self.assertFalse(claimed2)
            self.assertEqual(st2["vip_days_left"], 30)

            # 黑金期间解析不消耗每日普通额度
            for i in range(3):
                allowed, _, reason = self.store.can_consume("vip_u1", f"https://v.douyin.com/v{i}")
                self.assertTrue(allowed)
                self.assertEqual(reason, "")
                st, src = self.store.consume_after_success("vip_u1", f"https://v.douyin.com/v{i}")
                self.assertEqual(src, "vip")
            self.assertEqual(st["daily_remaining"], 5)

            # 达到黑金单日公平防刷软上限
            allowed, _, reason = self.store.can_consume("vip_u1", "https://v.douyin.com/v_extra")
            self.assertFalse(allowed)
            self.assertEqual(reason, "VIP_FAIR_CAP")

        # 超过活动截止日期后不可领取
        with patch.object(q, "EARLY_BIRD_VIP_DAYS", 30), \
             patch.object(q, "EARLY_BIRD_UNTIL", "2027-01-07"), \
             patch.object(q, "today_str", return_value="2027-01-08"):
            st_late, _ = self.store.ensure_user("late_u2")
            self.assertFalse(st_late["can_claim_early_bird"])
            with self.assertRaises(ValueError):
                self.store.claim_early_bird("late_u2")

    def test_daily_quota_resets_without_carryover_when_non_vip(self):
        with patch.object(q, "EARLY_BIRD_VIP_DAYS", 0), \
             patch.object(q, "today_str", return_value="2026-12-07"):
            st, _ = self.store.ensure_user("u1")
            self.assertFalse(st["is_vip"])
            self.assertEqual(st["daily_remaining"], 5)
            self.store.consume_after_success("u1", "https://v.douyin.com/a1")
            st, src = self.store.consume_after_success("u1", "https://v.douyin.com/a2")
            self.assertEqual(src, "daily")
            self.assertEqual(st["daily_remaining"], 3)

        # 次日零点重置为 5 次，不累加前一天剩余
        with patch.object(q, "EARLY_BIRD_VIP_DAYS", 0), \
             patch.object(q, "today_str", return_value="2026-12-08"):
            st = self.store.get_status("u1")
            self.assertEqual(st["daily_remaining"], 5)
            self.assertEqual(st["bonus_remaining"], 0)

    def test_invite_extends_vip_and_permanent_bonus_deduction_order(self):
        with patch.object(q, "EARLY_BIRD_VIP_DAYS", 0), \
             patch.object(q, "INVITE_ENABLED", True), \
             patch.object(q, "INVITE_VIP_DAYS", 7), \
             patch.object(q, "today_str", return_value="2026-12-07"):
            self.store.ensure_user("inviter")
            st_new, rewarded = self.store.ensure_user("invitee", inviter_id="inviter")
            self.assertTrue(rewarded)
            self.assertTrue(st_new["is_vip"])
            self.assertEqual(st_new["vip_days_left"], 7)
            self.assertEqual(st_new["bonus_remaining"], 5)

            st_inv = self.store.get_status("inviter")
            self.assertTrue(st_inv["is_vip"])
            self.assertEqual(st_inv["vip_days_left"], 7)
            self.assertEqual(st_inv["bonus_remaining"], 5)
            self.assertEqual(st_inv["invited_count"], 1)

            # 模拟黑金到期后，验证先扣当日免费，再扣永久额度
            self.store.conn.execute("UPDATE users SET vip_until = 0 WHERE user_id = 'inviter'")
            self.store.conn.commit()
            for i in range(5):
                st_inv, src = self.store.consume_after_success("inviter", f"https://v.douyin.com/x{i}")
                self.assertEqual(src, "daily")
            self.assertEqual(st_inv["daily_remaining"], 0)
            self.assertEqual(st_inv["bonus_remaining"], 5)

            st_inv, src = self.store.consume_after_success("inviter", "https://v.douyin.com/x5")
            self.assertEqual(src, "bonus")
            self.assertEqual(st_inv["bonus_remaining"], 4)

            # 10 分钟内同链接不重复扣费
            st_inv, src = self.store.consume_after_success("inviter", "https://v.douyin.com/x5")
            self.assertEqual(src, "cached_free")
            self.assertEqual(st_inv["bonus_remaining"], 4)

    def test_token_and_rate_limiter(self):
        tok = q.sign_token("wx_abc123")
        self.assertEqual(q.verify_token(tok), "wx_abc123")
        self.assertIsNone(q.verify_token(tok + "x"))

        limiter = q.RateLimiter(limit=2, window_seconds=60)
        self.assertTrue(limiter.allow("ip1"))
        self.assertTrue(limiter.allow("ip1"))
        self.assertFalse(limiter.allow("ip1"))
        self.assertTrue(limiter.allow("ip2"))

    def test_feedback_submit_and_adopt_reward(self):
        with patch.object(q, "FEEDBACK_VIP_DAYS", 7):
            item = self.store.submit_feedback("fb_u1", "bug", "抖音图文链接有时解析超时，建议优化重试", "wx_haiyong")
            self.assertEqual(item["status"], "pending")
            self.assertEqual(len(self.store.list_user_feedbacks("fb_u1")), 1)

            adopted, rewarded = self.store.review_feedback(item["id"], "adopt", reply="感谢反馈，已修复！")
            self.assertTrue(rewarded)
            self.assertEqual(adopted["status"], "adopted")
            self.assertEqual(adopted["reward_days"], 7)

            st = self.store.get_status("fb_u1")
            self.assertTrue(st["is_vip"])
            self.assertEqual(st["vip_days_left"], 7)

            # 重复采纳不会重复送天数
            _, rewarded_again = self.store.review_feedback(item["id"], "adopt")
            self.assertFalse(rewarded_again)
            self.assertEqual(self.store.get_status("fb_u1")["vip_days_left"], 7)


if __name__ == "__main__":
    unittest.main()
