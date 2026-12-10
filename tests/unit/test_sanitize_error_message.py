"""``sanitize_error_message`` pública y aplicada en bulk (7.1.0, util_bbdd_web G68)."""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError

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


def test_bulk_partition_errors_are_sanitized() -> None:
    message = ParallelBulkLoader._partition_error(3, _integrity())

    assert message.startswith("partición 3: ")
    assert "secreto" not in message and "[SQL:" not in message


def test_dump_alias_is_the_same_function() -> None:
    from util_bbdd.dump._sql_utils import error_message

    assert error_message is sanitize_error_message
