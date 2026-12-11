import unittest

import httpx

from bilibili_share import BiliShare, EpisodeUnavailable
from media_limits import MAX_BYTES


class BiliSizeTests(unittest.IsolatedAsyncioTestCase):
    async def resolve(self, advertised, actual_size, small_size):
        def upstream(request):
            path = request.url.path
            if path.endswith("/view"):
                return httpx.Response(200, json={"data": {"title": "test", "owner": {"name": "author"},
                                                        "pages": [{"cid": 1}]}})
            if path.endswith("/playurl"):
                large = int(request.url.params["qn"]) > 32
                name, size = ("large", advertised) if large else ("small", small_size)
                return httpx.Response(200, json={"data": {"durl": [{
                    "size": size, "url": "https://media.bilivideo.com/" + name}]}})
            size = actual_size if path == "/large" else small_size
            return httpx.Response(206, headers={"Content-Range": f"bytes 0-63/{size}"},
                                  content=b"\x00\x00\x00\x18ftypisom" + bytes(52))

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            return await BiliShare().public_video(client, "BV123")

    async def test_falls_back_for_advertised_or_actual_oversize(self):
        for size in (MAX_BYTES + 1, 0, 128):
            with self.subTest(advertised=size):
                result = await self.resolve(size, MAX_BYTES + 1, MAX_BYTES)
                self.assertTrue(result.video_url.endswith("/small"))

    async def test_no_playable_size_fails_before_returning_media(self):
        with self.assertRaisesRegex(EpisodeUnavailable, "200 MiB"):
            await self.resolve(MAX_BYTES + 1, MAX_BYTES + 1, MAX_BYTES + 1)
