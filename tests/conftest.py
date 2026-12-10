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
    from tests.support import BASE_ENV

    return lambda env="dev": load_settings({**BASE_ENV, "DATABASE_URL": db_url, "APP_ENV": env})
