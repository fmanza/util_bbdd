"""``sanitize_error_message`` pública y aplicada en bulk (7.1.0, util_bbdd_web G68)."""

from __future__ import annotations

import time

import pytest

from sqlalchemy.exc import IntegrityError

from util_bbdd._core.sanitize import mask_credentials
from util_bbdd.bulk._execution.parallel_loader import ParallelBulkLoader
from util_bbdd.exceptions import sanitize_error_message


def _integrity() -> IntegrityError:
    return IntegrityError(
        "INSERT INTO t (id) VALUES (?)", {"id": 42}, Exception("Duplicate entry 'secreto' for key 'PRIMARY'")
    )


def test_public_function_strips_statement_parameters_url_and_values() -> None:
    text = sanitize_error_message(_integrity())

    assert "Duplicate entry '…' for key 'PRIMARY'" in text
    assert "secreto" not in text and "[SQL:" not in text and "42" not in text


def test_url_is_removed() -> None:
    assert sanitize_error_message("no conecta a postgresql://u:clave@host/db") == "no conecta a [url]"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("(1292, \"Truncated incorrect DOUBLE value: 'V'x'\")", "(1292, \"Truncated incorrect DOUBLE value: '…'\")"),
        ('value "V" is out of range for type integer', 'value "…" is out of range for type integer'),
        ('date/time field value out of range: "V"', 'date/time field value out of range: "…"'),
        (
            "The conversion of the nvarchar value 'V' overflowed an int column.",
            "The conversion of the nvarchar value '…' overflowed an int column.",
        ),
        (
            "ORA-01722: unable to convert string value containing 'V' to a number: C",
            "ORA-01722: unable to convert string value containing … to a number: C",
        ),
        (
            "ORA-01722: unable to convert string value containing V",
            "ORA-01722: unable to convert string value containing …",
        ),
    ],
)
def test_row_values_are_masked(message: str, expected: str) -> None:
    """COR-15."""
    assert sanitize_error_message(message) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("connection failed: password=CLAVE host=h", "connection failed: password=*** host=h"),
        ('PWD="CLA VE";UID=u', "PWD=***;UID=u"),
        ("Pwd={CLA;VE};UID=u", "Pwd=***;UID=u"),
        ("tcps://h/s?wallet_password=CLAVE&x=1", "tcps://h/s?wallet_password=***&x=1"),
        ("DPY-6005: scott/CLAVE@h:1521/s", "DPY-6005: scott/***@h:1521/s"),
        ('scott/"CL/A@VE"@h/s', "scott/***@h/s"),
        ("scott/CL@VE@h", "scott/***@h"),
        ("jdbc:hsqldb:hsql://h/db;password=CLA VE;crypt_key=CLAVE;user=SA", None),
    ],
)
def test_credentials_are_masked(text: str, expected: str | None) -> None:
    masked = mask_credentials(text)
    assert masked == (expected or "jdbc:hsqldb:hsql://h/db;password=***;crypt_key=***;user=SA")
    assert "VE" not in sanitize_error_message(text)


@pytest.mark.parametrize(
    "text",
    [
        "h:1521/ventas",
        "C:\\datos/copia@2.db",
        "/srv/app@1/t.db",
        "correo a u@h",
        "password authentication failed for user",
    ],
)
def test_text_without_credentials_is_untouched(text: str) -> None:
    assert mask_credentials(text) == text


def test_masking_is_linear() -> None:
    started = time.perf_counter()
    for text in ("a/" * 50_000, "password " * 20_000, '"' * 20_000, "a/b" * 30_000):
        sanitize_error_message(text)
    assert time.perf_counter() - started < 2


def test_bulk_partition_errors_are_sanitized() -> None:
    message = ParallelBulkLoader._partition_error(3, _integrity())

    assert message.startswith("partición 3: ")
    assert "secreto" not in message and "[SQL:" not in message


def test_dump_alias_is_the_same_function() -> None:
    from util_bbdd.dump._sql_utils import error_message

    assert error_message is sanitize_error_message
