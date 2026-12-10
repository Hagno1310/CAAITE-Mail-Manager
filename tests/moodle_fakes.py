"""Moodle giả cho test: httpx.MockTransport trả fixture trong tests/fixtures/."""

import json
from pathlib import Path

import httpx

from app import moodle

FIXTURES = Path(__file__).parent / "fixtures"
COURSES = json.loads((FIXTURES / "moodle_courses.json").read_text(encoding="utf-8"))
CATEGORIES = json.loads((FIXTURES / "moodle_categories.json").read_text(encoding="utf-8"))
# Response thật từ courses.ptitai.org (đã bỏ "contacts")
REAL_COURSES = json.loads((FIXTURES / "moodle_real_courses.json").read_text(encoding="utf-8"))
REAL_CATEGORIES = json.loads((FIXTURES / "moodle_real_categories.json").read_text(encoding="utf-8"))
MOODLE_URL = "https://lms.ptitai.org"
PNG_BYTES = bytes([0x89]) + b"PNG" + bytes([13, 10, 26, 10]) + bytes(100)  # ảnh PNG giả

NOW = 1767225600  # 01/01/2026


class FakeMoodle:
    """Moodle giả qua httpx.MockTransport: trả fixture, đếm số lần gọi."""

    def __init__(self, handler=None, courses=COURSES, categories=CATEGORIES):
        self.calls = []
        self.handler = handler or self.serve_fixtures
        self.courses, self.categories = courses, categories

    def serve_fixtures(self, request):
        if "pluginfile.php" in request.url.path:  # tải ảnh khoá học
            return httpx.Response(200, content=PNG_BYTES, headers={"content-type": "image/png"})
        fn = request.url.params["wsfunction"]
        body = self.courses if fn == "core_course_get_courses_by_field" else self.categories
        return httpx.Response(200, json=body)

    def __call__(self, request):
        self.calls.append(request)
        return self.handler(request)


def make_client(fake, clock=lambda: NOW):
    http = httpx.Client(transport=httpx.MockTransport(fake))
    return moodle.MoodleClient(MOODLE_URL, "secret-token", http=http, clock=clock)
