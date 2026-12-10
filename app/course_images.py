"""Tự host ảnh khoá học (SPEC mục 5): URL ảnh trên Moodle cần token, không được lộ trong mail.

Ảnh tải về `{DATA_DIR}/course-images/{course_id}-{hash}.{ext}`, phục vụ public tại `/public/course-images/`.
Tên file theo nội dung: ảnh đổi thì file mới, file cũ giữ lại để mail đã gửi vẫn hiện đúng ảnh cũ.
"""

import hashlib
import os
import re
import tempfile
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

from app.config import Settings
from app.moodle import Course, MoodleClient, MoodleError

MAX_BYTES = 5 * 1024 * 1024
# ext → (nhận diện theo nội dung thật, media type). Không tin content-type Moodle trả về.
IMAGE_TYPES = {
    "png": (lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"), "image/png"),
    "jpg": (lambda b: b.startswith(b"\xff\xd8\xff"), "image/jpeg"),
    "gif": (lambda b: b[:6] in (b"GIF87a", b"GIF89a"), "image/gif"),
    "webp": (lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP", "image/webp"),
}
SERVED_NAME = re.compile(r"\d+-[0-9a-f]{10}\.(" + "|".join(IMAGE_TYPES) + ")")


def _extension(body: bytes) -> str | None:
    return next((ext for ext, (matches, _) in IMAGE_TYPES.items() if matches(body)), None)


def store_course_image(client: MoodleClient, course: Course, images_dir: Path, base_url: str) -> tuple[str, str | None]:
    """Tải ảnh khoá học về, trả (course_image_url, lỗi). Không có ảnh → ("", None). Lỗi → ("", thông báo)."""
    if not course.image_source_url:
        return "", None
    try:
        body = client.download(course.image_source_url, MAX_BYTES)
    except MoodleError as e:
        return "", str(e)
    ext = _extension(body)
    if ext is None:
        return "", "File ảnh khoá học không phải PNG/JPEG/GIF/WebP"
    name = f"{course.id}-{hashlib.sha256(body).hexdigest()[:10]}.{ext}"
    try:
        images_dir.mkdir(parents=True, exist_ok=True)
        target = images_dir / name
        if not target.exists():
            # Ghi ra file tạm tên riêng rồi đổi tên (nguyên tử): hai request cùng lúc không đè nhau.
            fd, tmp = tempfile.mkstemp(dir=images_dir, prefix=".tmp-")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(body)
                os.replace(tmp, target)
            finally:
                Path(tmp).unlink(missing_ok=True)
    except OSError as e:
        return "", f"Không lưu được ảnh khoá học lên đĩa ({type(e).__name__})"
    return f"{base_url}/public/course-images/{name}", None


def build_router() -> APIRouter:
    router = APIRouter()

    @router.get("/public/course-images/{name}")
    def serve(request: Request, name: str):
        """Public (không cần đăng nhập): người nhận mail tải ảnh từ đây."""
        if not SERVED_NAME.fullmatch(name):
            raise HTTPException(404)
        path = Path(request.app.state.images_dir) / name
        if not path.is_file():
            raise HTTPException(404)
        media_type = IMAGE_TYPES[name.rsplit(".", 1)[1]][1]
        # Tên file theo nội dung nên không bao giờ đổi → cache lâu được.
        headers = {"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"}
        return FileResponse(path, media_type=media_type, headers=headers)

    return router


def install(app: FastAPI, settings: Settings) -> None:
    app.state.images_dir = Path(settings.data_dir) / "course-images"
    app.include_router(build_router())
