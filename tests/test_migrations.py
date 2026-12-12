from alembic import command
from sqlalchemy import create_engine, inspect

from tests.support import alembic_config

TABLES = {"templates", "campaigns", "campaign_recipients", "suppressions", "campaign_rows", "users"}


def tables(url):
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names()) - {"alembic_version"}
    finally:
        engine.dispose()


def test_upgrade_creates_all_tables(db_url):
    assert tables(db_url) == TABLES


def test_downgrade_then_upgrade_is_clean(db_url):
    cfg = alembic_config(db_url)
    command.downgrade(cfg, "base")
    assert tables(db_url) == set()
    command.upgrade(cfg, "head")
    assert tables(db_url) == TABLES
