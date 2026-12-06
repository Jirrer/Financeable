import io
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest
from werkzeug.datastructures import FileStorage

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent


# app.py, models and src/ live in the project root, so make it importable.
sys.path.insert(0, str(ROOT_DIR))
SCHEMA_PATH = ROOT_DIR / "schema.sql"  # adjust if schema.sql lives elsewhere
TEST_DB_PATH = TESTS_DIR / "Financeable_unit_test.db"

# Must be set BEFORE importing the app, which reads them at import time.
os.environ["DATABASE_LOCATION"] = str(TEST_DB_PATH)

import app as app_module
from models import db as _db, User


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

from datetime import date
from sqlalchemy import text

DUMMY_USERNAME = "dummyuser"
DUMMY_PASSWORD = "password"

# (date, category, value, info). Categories are enum member names.
DUMMY_ROWS = {
    "purchase": [  # PurchaseType
        (date(2024, 1, 3), "RENT", 1200.00, "January rent"),
        (date(2024, 1, 5), "FOOD_DRINK", 5.00, "Coffee Shop"),
        (date(2024, 1, 9), "GAS", 42.75, "Gas Station"),
        (date(2024, 1, 12), "SUBSCRIPTION", 15.99, "Streaming service"),
        (date(2024, 1, 16), "FOOD_DRINK", 45.50, "Grocery Store"),
        (date(2024, 1, 20), "SHOPPING", 89.99, "Clothing store"),
        (date(2024, 1, 25), "LOAN", 250.00, "Student loan"),
        (date(2024, 2, 2), "MISC", 20.00, "Miscellaneous"),
    ],
    "income": [  # IncomeType
        (date(2024, 1, 1), "PAYROLL", 2500.00, "Paycheck"),
        (date(2024, 1, 15), "PAYROLL", 2500.00, "Paycheck"),
        (date(2024, 1, 31), "PASSIVE", 12.34, "Savings interest"),
    ],
    "transfer": [  # TransferType
        (date(2024, 1, 10), "TRANSFER", 300.00, "To savings"),
        (date(2024, 2, 1), "TRANSFER", 100.00, "From savings"),
    ],
}


def populate_dummy_data(db):
    """Insert one dummy user with purchases, income and transfers."""
    password_hash = app_module.bcrypt.generate_password_hash(DUMMY_PASSWORD).decode("utf-8")

    user_id = db.session.execute(
        text('INSERT INTO "user" (username, password, email) VALUES (:u, :p, :e)'),
        {"u": DUMMY_USERNAME, "p": password_hash, "e": "dummy@example.com"},
    ).lastrowid

    for table, rows in DUMMY_ROWS.items():
        db.session.execute(
            text(
                f'INSERT INTO "{table}" (user_id, date, category, value, info) '
                "VALUES (:user_id, :date, :category, :value, :info)"
            ),
            [
                {"user_id": user_id, "date": d.isoformat(), "category": c, "value": v, "info": i}
                for d, c, v, i in rows
            ],
        )


def _release_connections():
    """Close open connections so the DB file can be safely replaced."""
    _db.session.remove()
    _db.engine.dispose()


def _build_schema():
    """Empty the previous test DB and rebuild it from schema.sql.

    The file isn't deleted: Windows refuses while any connection is open.
    """
    schema = SCHEMA_PATH.read_text(encoding="utf-8")

    with closing(sqlite3.connect(TEST_DB_PATH)) as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        objects = conn.execute(
            "SELECT type, name FROM sqlite_master "
            "WHERE type IN ('view', 'table') AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for kind, name in sorted(objects, reverse=True):  # views first
            conn.execute(f'DROP {kind.upper()} IF EXISTS "{name}"')
        conn.executescript(schema)
        conn.commit()


@pytest.fixture(autouse=True)
def unit_test_db():
    """Fresh, populated unit test DB for every test.

    The file is left on disk afterwards so you can inspect it.
    """
    with app_module.app.app_context():
        # Safety check: never run tests against a non-test database.
        actual = _db.engine.url.database
        if not actual or Path(actual).resolve() != TEST_DB_PATH:
            pytest.exit(f"Refusing to run: app is using {actual!r}, not {TEST_DB_PATH}")

        _release_connections()
        _build_schema()
        populate_dummy_data(_db)
        _db.session.commit()
        _db.session.remove()

    with app_module.app.app_context():
        yield _db
        _release_connections()


@pytest.fixture
def seeded_db(unit_test_db):
    with app_module.app.app_context():
        user = User(username="testuser", password="password", email="test@example.com")
        unit_test_db.session.add(user)
        unit_test_db.session.commit()
    return unit_test_db


# --------------------------------------------------------------------------
# App and client
# --------------------------------------------------------------------------

@pytest.fixture
def app(unit_test_db, monkeypatch):
    app_module.app.config["TESTING"] = True
    monkeypatch.setattr(app_module.limiter, "enabled", False)
    with app_module.app.app_context():
        yield app_module.app

@pytest.fixture
def client(app):
    with app.test_client() as c:
        yield c


# --------------------------------------------------------------------------
# CSV uploads
# --------------------------------------------------------------------------

def _csv_factory(csv_data):
    """Return a function that builds a new FileStorage on each call."""
    def _make():
        return FileStorage(
            stream=io.BytesIO(csv_data.encode("utf-8")),
            filename="test.csv",
            content_type="text/csv",
        )
    return _make


@pytest.fixture
def mock_valid_csv_file():
    return _csv_factory(
        "Date,Description,Amount\n"
        "2024-01-15,Coffee Shop,-5.00\n"
        "2024-01-16,Grocery Store,-45.50\n"
    )


@pytest.fixture
def mock_no_header_csv_file():
    return _csv_factory(
        "2o2o-01-15,Gas,27.32\n"
        "z0z4-01-15,Coffee Shop,-5.00\n"
        "2024-01-16,Grocery Store,-45.50\n"
    )


@pytest.fixture
def mock_bad_date_csv_file():
    return _csv_factory(
        "Date,Description,Amount\n"
        "zoz4-01-15,Coffee Shop,-5.00\n"
        "2024-o1-16,Grocery Store,-45.50\n"
    )


# --------------------------------------------------------------------------
# Mocks
# --------------------------------------------------------------------------

@pytest.fixture
def mock_get_transactions(monkeypatch):
    import src.getTransactions as gt

    def fake_run(report, returnType):
        return [{"date": "2024-01-15", "description": "Coffee Shop", "amount": -5.00}]

    monkeypatch.setattr(gt, "run", fake_run)
    return fake_run


@pytest.fixture
def mock_valid_user(monkeypatch):
    import src.uploadTransaction as ut

    monkeypatch.setattr(ut, "validateUser", lambda uid: True)
    return True