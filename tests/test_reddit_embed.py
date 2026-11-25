import html
import json
import unittest
from unittest.mock import patch

from yt_dlp import YoutubeDL
from yt_dlp.extractor import get_info_extractor
from yt_dlp.extractor.reddit import RedditIE as UpstreamRedditIE
from yt_dlp.utils import ExtractorError

from vrka_core.reddit_embed import RedditIE, parse_public_embed, public_reddit_embeds


POST_URL = "https://www.reddit.com/r/example/comments/abc123/"
MEDIA_URL = "https://packaged-media.redd.it/movie/hd.mp4?token=one&format=mp4"


def player(post_id, *urls):
    data = {"playbackMp4s": {
        "duration": 47.5,
        "permutations": [
            {"source": {"url": url, "videoCodec": "H264",
                        "dimensions": {"width": 360, "height": 640}}}
            for url in urls
        ],
    }}
    return (f'<shreddit-player post-id="t3_{post_id}" '
            f'packaged-media-json="{html.escape(json.dumps(data))}"></shreddit-player>')


class RedditEmbedTests(unittest.TestCase):
    def test_only_formats_from_the_requested_post_and_reddit_media_host_are_used(self):
        page = (
            "<h1>Title &amp; subtitle</h1>"
            + player("unrelated", "https://packaged-media.redd.it/another.mp4")
            + player("abc123",
                     "https://packaged-media.redd.it.example.com/wrong.mp4",
                     "https://user@packaged-media.redd.it/wrong.mp4",
                     MEDIA_URL)
        )
        info = parse_public_embed(page, "abc123")
        self.assertEqual(info["title"], "Title & subtitle")
        self.assertEqual(info["duration"], 47.5)
        self.assertEqual([fmt["url"] for fmt in info["formats"]], [MEDIA_URL])
        self.assertEqual(info["formats"][0]["height"], 640)

    def test_authentication_message_retries_the_public_embed_for_a_guest(self):
        error = ExtractorError("Account authentication is required. Sign in.", expected=True)
        with (
            patch.object(UpstreamRedditIE, "_real_extract", side_effect=error),
            patch.object(RedditIE, "_is_logged_in", False),
            patch.object(RedditIE, "_extract_public_embed", return_value={"id": "abc123"}) as fetch,
        ):
            self.assertEqual(RedditIE()._real_extract(POST_URL), {"id": "abc123"})
        fetch.assert_called_once_with(POST_URL)

    def test_private_subreddit_preserves_the_original_error(self):
        error = ExtractorError("Private subreddit; an account that has been approved is required", expected=True)
        with (
            patch.object(UpstreamRedditIE, "_real_extract", side_effect=error),
            patch.object(RedditIE, "_extract_public_embed") as fetch,
        ):
            with self.assertRaises(ExtractorError) as caught:
                RedditIE()._real_extract(POST_URL)
        self.assertIs(caught.exception, error)
        fetch.assert_not_called()

    def test_registration_is_limited_to_the_cli_context(self):
        original = get_info_extractor("Reddit")
        with public_reddit_embeds(), YoutubeDL({"quiet": True}) as ydl:
            self.assertIsInstance(ydl.get_info_extractor("Reddit"), RedditIE)
        self.assertIs(get_info_extractor("Reddit"), original)
