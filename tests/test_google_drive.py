import unittest
import queue
import threading
from email.message import Message
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from yt_dlp import YoutubeDL
from yt_dlp.extractor import get_info_extractor
from yt_dlp.extractor.googledrive import GoogleDriveIE as UpstreamGoogleDriveIE
from yt_dlp.utils import ExtractorError

from vrka_core.google_drive import GoogleDriveIE, confirmation_url, google_drive_source_fallback, is_google_drive_file_url
from vrka_core.failure_classifier import FailureCategory, classify_failure
from vrka_downloader import DownloadTask, VRKADownloader, YTDLPCommandError

VIDEO_ID = '1ruPptYDkn_0mWdM3Yxb1rjRlKCe9aMyN'
URL = f'https://drive.google.com/file/d/{VIDEO_ID}/view?resourcekey=secret-key'
DIRECT = f'https://drive.usercontent.google.com/download?id={VIDEO_ID}&export=download&confirm=t'


def response(content_type, disposition=None, body=b'', url=DIRECT):
    obj = MagicMock()
    obj.url = url
    obj.headers = Message()
    obj.headers['Content-Type'] = content_type
    if disposition:
        obj.headers['Content-Disposition'] = disposition
    obj.read.return_value = body
    return obj


class GoogleDriveTests(unittest.TestCase):
    def test_url_matching_rejects_spoofed_hosts_and_folders(self):
        self.assertTrue(is_google_drive_file_url(URL))
        self.assertTrue(is_google_drive_file_url(f'https://drive.google.com/open?id={VIDEO_ID}'))
        self.assertFalse(is_google_drive_file_url(f'https://drive.google.com.evil.com/file/d/{VIDEO_ID}/view'))
        self.assertFalse(is_google_drive_file_url(f'https://drive.google.com/drive/folders/{VIDEO_ID}'))

    def test_public_original_when_playback_api_fails(self):
        original = ExtractorError('HTTP Error 403', expected=True)
        item = response('video/mp4', 'attachment; filename="video.mp4"')
        with patch.object(UpstreamGoogleDriveIE, '_real_extract', side_effect=original), \
             patch.object(GoogleDriveIE, '_request_webpage', return_value=item) as request, \
             patch.object(GoogleDriveIE, 'to_screen'):
            result = GoogleDriveIE()._real_extract(URL)
        self.assertEqual(result['title'], 'video.mp4')
        self.assertEqual(result['formats'][0]['url'], DIRECT)
        self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)['resourcekey'], ['secret-key'])
        item.close.assert_called_once()

    def test_reject_html_nonvideo_and_external_redirects(self):
        extractor = GoogleDriveIE()
        for item in (response('text/html', body=b'<html>sign in</html>'),
                     response('image/png', 'attachment; filename="image.png"'),
                     response('video/mp4', 'attachment; filename="video.mp4"', url='https://evil.example/video.mp4')):
            with self.subTest(content_type=item.headers['Content-Type']), \
                 patch.object(extractor, '_request_webpage', return_value=item):
                self.assertIsNone(extractor._extract_source_file(URL))

    def test_confirm_form_preserves_fields_and_rejects_external_hosts_or_wrong_id(self):
        page = f'<form id="download-form" action="/download"><input name="id" value="{VIDEO_ID}"><input name="confirm" value="t"></form>'
        target = confirmation_url(page, 'https://drive.usercontent.google.com/', VIDEO_ID)
        self.assertEqual(parse_qs(urlsplit(target).query)['confirm'], ['t'])
        self.assertIsNone(confirmation_url(page.replace('/download', 'https://evil.example/download'), DIRECT, VIDEO_ID))
        self.assertIsNone(confirmation_url(page.replace(VIDEO_ID, 'other'), DIRECT, VIDEO_ID))

    def test_confirmation_page_resolves_the_original_video(self):
        html = (f'<form id="download-form" action="/download"><input name="id" value="{VIDEO_ID}">'
                '<input name="confirm" value="token"></form>').encode()
        first = response('text/html', body=html)
        second = response('video/mp4', 'attachment; filename="example.mp4"')
        extractor = GoogleDriveIE()
        with patch.object(extractor, '_request_webpage', side_effect=[first, second]) as request:
            result = extractor._extract_source_file(URL)
        self.assertEqual(result['formats'][0]['ext'], 'mp4')
        self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)['confirm'], ['token'])
        first.close.assert_called_once()
        second.close.assert_called_once()

    def test_registration_restores_extractor(self):
        original = get_info_extractor('GoogleDrive')
        with google_drive_source_fallback(), YoutubeDL({'quiet': True}) as ydl:
            self.assertIsInstance(ydl.get_info_extractor('GoogleDrive'), GoogleDriveIE)
        self.assertIs(get_info_extractor('GoogleDrive'), original)

    def test_access_error_stays_visible_and_does_not_open_browser_fallback(self):
        result = classify_failure('ERROR: [GoogleDrive] Google Drive video could not be accessed.')
        self.assertEqual(result.category, FailureCategory.AUTHENTICATION)
        self.assertFalse(result.is_recoverable)
        self.assertIn('sharing permissions', result.friendly_message)

    def test_access_error_does_not_retry_as_a_frame_rate_problem(self):
        downloader = VRKADownloader.__new__(VRKADownloader)
        downloader.ui_queue = queue.Queue()
        error = YTDLPCommandError('Access denied', category='authentication')
        downloader._execute_ytdlp_command = MagicMock(side_effect=error)
        task = DownloadTask('test', URL, 'video', {'fps60': True, 'quality': 'Best Available'})
        with patch('vrka_downloader.build_standard_ytdlp_command', return_value=(None, [])):
            with self.assertRaises(YTDLPCommandError):
                downloader._run_standard_subprocess_task(task, '/tmp', threading.Event())
        self.assertEqual(downloader._execute_ytdlp_command.call_count, 1)

if __name__ == '__main__':
    unittest.main()
