import os

import pytest
from alembic import command
from sqlalchemy import create_engine, make_url, text

from tests.support import alembic_config

def _test_db_url() -> str:
    """DB `mailtools_test` cạnh DATABASE_URL; ghi đè bằng TEST_DATABASE_URL khi chạy ngoài Docker."""
    if url := os.environ.get("TEST_DATABASE_URL"):
        return url
    return make_url(os.environ["DATABASE_URL"]).set(database="mailtools_test").render_as_string(hide_password=False)

@pytest.fixture(scope="session")
def db_url() -> str:
    url = _test_db_url()
    # test xoá sạch schema: chỉ cho chạy trên DB tên *_test
    assert make_url(url).database.endswith("_test"), f"DB test phải có tên *_test: {make_url(url).database}"
    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    engine.dispose()
    command.upgrade(alembic_config(url), "head")
    return url


@pytest.fixture
def settings_for(db_url):
    from app.config import load_settings
    from tests.support import BASE_ENV, PROD_ENV

    return lambda env="dev": load_settings({**BASE_ENV, "DATABASE_URL": db_url, "APP_ENV": env,
                                            **(PROD_ENV if env == "prod" else {})})


@pytest.fixture
def clean_db(db_url):
    """Xoá sạch dữ liệu trước mỗi test dùng DB."""
    engine = create_engine(db_url)
    with engine.begin() as c:
        c.execute(text("TRUNCATE campaign_rows, campaign_recipients, campaigns, templates, suppressions, users RESTART IDENTITY CASCADE"))
    engine.dispose()


STAFF_EMAIL = "staff@ptitai.org"


@pytest.fixture
def signed_in_client(settings_for, clean_db, tmp_path):
    """TestClient đã đăng nhập bằng STAFF_EMAIL (giả lập Google)."""
    from fastapi.testclient import TestClient

    from app import auth
    from app.main import create_app

    with TestClient(create_app(settings_for("dev"), start_worker=False), follow_redirects=False) as c:
        c.app.state.images_dir = tmp_path / "course-images"  # không ghi vào volume dev
        c.app.dependency_overrides[auth.google_identity] = lambda: {"email": STAFF_EMAIL, "email_verified": True}
        assert c.get("/auth/callback").status_code == 303
        yield c
