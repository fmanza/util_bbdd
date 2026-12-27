"""Funciones propias de unos motores que no existen en otros (sesión 2026-12-26).

Medidas en MySQL 8.4, MariaDB 11.4, PostgreSQL 17, SQL Server 2022 y Oracle 23: se llamó a unas 240 funciones habituales en
cada uno y aquí están las que no reconoce. Una función que no aparece en ninguna lista no se comprueba.
"""

from __future__ import annotations

from typing import Any

from sqlglot import exp
from sqlglot.dialects.dialect import Dialect
from sqlglot.tokens import TokenType

from ._nodes import NotTranslatable, is_integer, target_sql, type_of, unparen

_LABEL = {
    "mysql": "MySQL",
    "mariadb": "MariaDB",
    "postgresql": "PostgreSQL",
    "sqlserver": "SQL Server",
    "oracle": "Oracle",
}
# PostgreSQL 16 y 17 ya tienen JSON_ARRAYAGG y JSON_VALUE, pero tratan los NULL y los errores de otra forma que MySQL y SQL Server.
_MISSING: dict[str, frozenset[str]] = {
    engine: frozenset(names.split())
    for engine, names in {
        "mysql": """
            ADD_MONTHS AGE APPROX_COUNT_DISTINCT ARRAY_AGG ATN2 BITAND BTRIM CARDINALITY CHARINDEX CHOOSE CHR
            COUNT_BIG DATALENGTH DATEADD DATEDIFF_BIG DATEFROMPARTS DATENAME DATEPART DATE_PART DATE_TRUNC
            DB_NAME DECODE DIFFERENCE DUMP EOMONTH FORMATMESSAGE GEN_RANDOM_UUID GETDATE GETUTCDATE HASHBYTES
            HEXTORAW HOST_NAME IIF INITCAP ISDATE ISJSON ISNUMERIC JSON_QUERY JUSTIFY_DAYS LEN LENGTHB LISTAGG
            MAKE_DATE MAKE_INTERVAL MAKE_TIMESTAMP MEDIAN MONTHS_BETWEEN NEWID NEXT_DAY NLSSORT NLS_UPPER
            NUMTODSINTERVAL NUMTOYMINTERVAL NVL NVL2 OBJECT_ID OBJECT_NAME ORA_HASH PARSENAME PATINDEX QUOTENAME
            QUOTE_IDENT QUOTE_LITERAL RAWTOHEX REGEXP_COUNT REGEXP_I_LIKE REGEXP_MATCH REGEXP_SPLIT_TO_ARRAY REMAINDER
            REPLICATE ROW_TO_JSON SCOPE_IDENTITY SPLIT_PART SQUARE STANDARD_HASH STR STRING_AGG STRING_TO_ARRAY
            STRPOS STUFF SUBSTRB SUSER_NAME SUSER_SNAME SYSDATETIME SYSUTCDATETIME SYS_CONTEXT SYS_GUID TO_CHAR
            TO_DATE TO_NCHAR TO_NUMBER TO_TIMESTAMP TRANSLATE TRUNC UNISTR USERENV WIDTH_BUCKET VSIZE
        """,
        "mariadb": """
            AGE APPROX_COUNT_DISTINCT ARRAY_AGG ATN2 BITAND BTRIM CARDINALITY CHARINDEX CHOOSE COUNT_BIG
            DATALENGTH DATEADD DATEDIFF_BIG DATEFROMPARTS DATENAME DATEPART DATE_PART DATE_TRUNC DB_NAME
            DIFFERENCE DUMP EOMONTH FORMATMESSAGE GEN_RANDOM_UUID GETDATE GETUTCDATE HASHBYTES HEXTORAW
            HOST_NAME IIF INITCAP ISDATE ISJSON ISNUMERIC JUSTIFY_DAYS LEN LISTAGG MAKE_DATE MAKE_INTERVAL
            MAKE_TIMESTAMP MONTHS_BETWEEN NEWID NEXT_DAY NLSSORT NLS_UPPER NUMTODSINTERVAL NUMTOYMINTERVAL
            OBJECT_ID OBJECT_NAME ORA_HASH PARSENAME PATINDEX QUOTENAME QUOTE_IDENT QUOTE_LITERAL RANDOM
            RAWTOHEX REGEXP_COUNT REGEXP_I_LIKE REGEXP_LIKE REGEXP_MATCH REGEXP_SPLIT_TO_ARRAY REMAINDER REPLICATE ROW_TO_JSON
            SCOPE_IDENTITY SPLIT_PART SQUARE STANDARD_HASH STR STRING_AGG STRING_TO_ARRAY STRPOS STUFF SUBSTRB
            SUSER_NAME SUSER_SNAME SYSDATETIME SYSUTCDATETIME SYS_CONTEXT TO_DATE TO_NCHAR TO_NUMBER
            TO_TIMESTAMP TRANSLATE TRUNC UNISTR USERENV WIDTH_BUCKET VSIZE
        """,
        "postgresql": """
            ADDDATE ADDTIME ADD_MONTHS AES_ENCRYPT APPROX_COUNT_DISTINCT ATN2 BIN CHARINDEX CHECKSUM CHOOSE
            COMPRESS CONV CONVERT_TZ COUNT_BIG CRC32 CURDATE CURTIME DATALENGTH DATEADD DATEDIFF DATEDIFF_BIG
            DATEFROMPARTS DATENAME DATEPART DATE_FORMAT DATE_SUB DAYNAME DAYOFMONTH DAYOFWEEK DAYOFYEAR DB_NAME
            DIFFERENCE DUMP ELT EOMONTH FIELD FIND_IN_SET FORMATMESSAGE FROM_BASE64 FROM_DAYS FROM_UNIXTIME
            GETDATE GETUTCDATE GROUP_CONCAT HASHBYTES HEX HEXTORAW HOST_NAME IFNULL IIF INET_ATON INET_NTOA
            INSTR ISDATE ISJSON ISNULL ISNUMERIC JSON_ARRAYAGG JSON_EXTRACT JSON_QUERY JSON_UNQUOTE JSON_VALUE
            LAST_DAY LCASE LEN LENGTHB LISTAGG LOCATE LOG2 MAKEDATE MAKETIME MEDIAN MICROSECOND MID MONTHNAME
            MONTHS_BETWEEN NEWID NEXT_DAY NLSSORT NLS_UPPER NUMTODSINTERVAL NUMTOYMINTERVAL NVL NVL2 OBJECT_ID
            OBJECT_NAME ORD ORA_HASH PARSENAME PATINDEX PERIOD_ADD PERIOD_DIFF QUARTER QUOTE QUOTENAME RAND
            RAWTOHEX REMAINDER REPLICATE SCOPE_IDENTITY SEC_TO_TIME SHA1 SHA2 SOUNDEX SPACE SQUARE STANDARD_HASH
            STR STRCMP STR_TO_DATE STUFF SUBDATE SUBSTRB SUBSTRING_INDEX SUBTIME SUSER_NAME SUSER_SNAME
            SYSDATETIME SYSUTCDATETIME SYS_CONTEXT SYS_GUID TIMEDIFF TIMESTAMPADD TIMESTAMPDIFF TIME_FORMAT
            TIME_TO_SEC TO_BASE64 TO_DAYS TO_NCHAR TO_SECONDS TRUNCATE UCASE UNHEX UNICODE UNIX_TIMESTAMP
            USERENV UUID WEEKDAY WEEKOFYEAR YEARWEEK VSIZE
        """,
        "sqlserver": """
            ADDDATE ADDTIME ADD_MONTHS AES_ENCRYPT AGE ARRAY_AGG ATAN2 BIN BITAND BIT_AND BIT_LENGTH BIT_OR
            BIT_XOR BTRIM CARDINALITY CEIL CHAR_LENGTH CHARACTER_LENGTH CHR CONV CONVERT_TZ CRC32 CURDATE
            CURTIME DATE_ADD DATE_FORMAT DATE_PART DATE_SUB DATE_TRUNC DAYNAME DAYOFMONTH DAYOFWEEK DAYOFYEAR
            DECODE DUMP ELT FIELD FIND_IN_SET FROM_BASE64 FROM_DAYS FROM_UNIXTIME GEN_RANDOM_UUID GROUP_CONCAT
            HEX HEXTORAW IFNULL INET_ATON INET_NTOA INITCAP INSTR JSON_ARRAYAGG JSON_EXTRACT JSON_UNQUOTE
            JUSTIFY_DAYS LAST_DAY LCASE LENGTH LENGTHB LISTAGG LN LOCATE LOG2 LPAD MAKEDATE MAKETIME MAKE_DATE
            MAKE_INTERVAL MAKE_TIMESTAMP MD5 MEDIAN MICROSECOND MID MOD MONTHNAME MONTHS_BETWEEN NEXT_DAY
            NLSSORT NLS_UPPER NUMTODSINTERVAL NUMTOYMINTERVAL NVL NVL2 OCTET_LENGTH ORD ORA_HASH PERIOD_ADD
            PERIOD_DIFF POSITION POW QUARTER QUOTE QUOTE_IDENT QUOTE_LITERAL RANDOM RAWTOHEX REGEXP_COUNT REGEXP_I_LIKE
            REGEXP_INSTR REGEXP_LIKE REGEXP_MATCH REGEXP_REPLACE REGEXP_SPLIT_TO_ARRAY REGEXP_SUBSTR REMAINDER
            REPEAT ROW_TO_JSON RPAD SEC_TO_TIME SHA1 SHA2 SPLIT_PART STANDARD_HASH STRCMP STRING_TO_ARRAY STRPOS
            STR_TO_DATE SUBDATE SUBSTR SUBSTRB SUBSTRING_INDEX SUBTIME SYS_CONTEXT SYS_GUID TIMEDIFF
            TIMESTAMPADD TIMESTAMPDIFF TIME_FORMAT TIME_TO_SEC TO_BASE64 TO_CHAR TO_DATE TO_DAYS TO_NCHAR
            TO_NUMBER TO_SECONDS TO_TIMESTAMP TRUNC UCASE UNHEX UNISTR UNIX_TIMESTAMP USERENV UUID WEEKDAY
            WEEKOFYEAR WIDTH_BUCKET YEARWEEK VSIZE
        """,
        "oracle": """
            ADDDATE ADDTIME AES_ENCRYPT AGE ATN2 BIN BIT_AND BIT_COUNT BIT_LENGTH BIT_OR BIT_XOR BTRIM CEILING
            CHARINDEX CHAR_LENGTH CHARACTER_LENGTH CHOOSE COMPRESS CONCAT_WS CONV CONVERT_TZ COT COUNT_BIG CRC32
            CURDATE CURTIME DATALENGTH DATEDIFF_BIG DATEFROMPARTS DATENAME DATEPART DATE_ADD DATE_FORMAT
            DATE_PART DATE_SUB DATE_TRUNC DAYNAME DAYOFMONTH DAYOFWEEK DAYOFYEAR DB_NAME DEGREES DIFFERENCE ELT
            EOMONTH FIELD FIND_IN_SET FORMAT FORMATMESSAGE FROM_BASE64 FROM_DAYS FROM_UNIXTIME GEN_RANDOM_UUID
            GETDATE GETUTCDATE GROUP_CONCAT HASHBYTES HEX HOST_NAME IFNULL IIF INET_ATON INET_NTOA ISDATE ISJSON
            ISNULL ISNUMERIC JSON_EXTRACT JSON_UNQUOTE JUSTIFY_DAYS LCASE LEFT LEN LOCATE LOG10 LOG2 MAKEDATE
            MAKETIME MAKE_DATE MAKE_INTERVAL MAKE_TIMESTAMP MD5 MICROSECOND MID MONTHNAME NEWID OBJECT_ID
            OBJECT_NAME OCTET_LENGTH ORD PARSENAME PATINDEX PERIOD_ADD PERIOD_DIFF PI POSITION POW QUARTER QUOTE
            QUOTENAME QUOTE_IDENT QUOTE_LITERAL RADIANS RAND RANDOM REGEXP_I_LIKE REGEXP_MATCH REGEXP_SPLIT_TO_ARRAY REPEAT
            REPLICATE RIGHT ROW_TO_JSON SCOPE_IDENTITY SEC_TO_TIME SHA1 SHA2 SPACE SPLIT_PART SQUARE STR STRCMP
            STRING_AGG STRING_TO_ARRAY STRPOS STR_TO_DATE STUFF SUBDATE SUBSTRING SUBSTRING_INDEX SUBTIME
            SUSER_NAME SUSER_SNAME SYSDATETIME SYSUTCDATETIME TIMEDIFF TIMESTAMPADD TIME_FORMAT TIME_TO_SEC
            TO_BASE64 TO_DAYS TO_SECONDS TRUNCATE UCASE UNHEX UNICODE UNIX_TIMESTAMP WEEKDAY WEEKOFYEAR YEARWEEK
        """,
    }.items()
}


#: Nombres que solo tiene SQL Server o que se inventa sqlglot.
_NOWHERE = frozenset(
    "STDEV STDEVP VAR VARP SIMILAR_TO_ESCAPE MATCH BITWISE_AND_AGG BITWISE_OR_AGG BITWISE_XOR_AGG".split()
)
_NOT_IN_SQLSERVER = frozenset(
    "STDDEV STDDEV_POP STDDEV_SAMP VARIANCE VARIANCE_POP VAR_POP VAR_SAMP COVAR_POP COVAR_SAMP CORR MATCH "
    "SIMILAR_TO_ESCAPE BITWISE_AND_AGG BITWISE_OR_AGG BITWISE_XOR_AGG".split()
)


def missing_functions(query: str, target: str, dialect: str) -> None:
    """Renuncia si ``query``, ya en el dialecto del destino, llama a una función que allí no existe.

    Se mira el SQL generado y no el árbol: sqlglot deja pasar tanto las funciones que no conoce como otras que conoce y el
    destino no tiene. Con el schema delante es una función del usuario.
    """
    missing = _MISSING[target] | (_NOWHERE if target != "sqlserver" else _NOT_IN_SQLSERVER)
    tokens = Dialect.get_or_raise(dialect).tokenize(query)
    for index, token in enumerate(tokens[:-1]):
        name = token.text.upper()
        if name not in missing or tokens[index + 1].token_type != TokenType.L_PAREN:
            continue
        quoted = token.token_type in (TokenType.IDENTIFIER, TokenType.STRING)
        if not quoted and not (index and tokens[index - 1].token_type == TokenType.DOT):
            raise NotTranslatable(f"la función {name}, que no existe en {_LABEL[target]}")


_Type = exp.DataType.Type
_MYSQL = ("mysql", "mariadb")
_BITWISE = (exp.BitwiseOr, exp.BitwiseXor, exp.BitwiseNot, exp.BitwiseLeftShift, exp.BitwiseRightShift)


def mariadb_operators(tree: Any, source: str) -> None:
    """MariaDB no tiene ``REGEXP_LIKE``, con la que MySQL guarda ``x REGEXP p``, ni ``LAG`` con valor por defecto."""
    if source == "mysql":
        for node in reversed(list(tree.find_all(exp.RegexpLike))):
            if node.args.get("flag") is None:
                node.replace(target_sql("({0} REGEXP {1})", node.this, node.expression, like=node))
    for node in tree.find_all(exp.Lag, exp.Lead):
        default = node.args.get("default")
        if default is not None and not isinstance(default, exp.Null):
            raise NotTranslatable("LAG o LEAD con un valor por defecto")
        node.set("default", None)


def _whole(node: Any, target: str) -> exp.Expr:
    """``node`` como entero: ``BITAND`` de Oracle quita los decimales y ``&`` no los admite."""
    if is_integer(node) or type_of(unparen(node)) in exp.DataType.INTEGER_TYPES:
        return exp.Paren(this=node.copy())
    template = {"postgresql": "CAST(TRUNC({0}) AS BIGINT)", "sqlserver": "CAST({0} AS BIGINT)"}
    return target_sql(template.get(target, "CAST(TRUNCATE({0}, 0) AS SIGNED)"), node)


def bitwise(tree: Any, source: str, target: str) -> None:
    """Operaciones de bits: en MySQL y MariaDB el resultado no tiene signo, y Oracle solo tiene ``BITAND``."""
    if source == "oracle":
        for node in reversed(list(tree.find_all(exp.Anonymous))):
            if node.name.upper() == "BITAND" and len(node.expressions) == 2:
                left, right = (_whole(item, target) for item in node.expressions)
                joined = exp.Paren(this=exp.BitwiseAnd(this=left, expression=right))
                joined.type = joined.this.type = exp.DataType.build("BIGINT")
                node.replace(joined)
    for node in tree.find_all(exp.BitwiseAnd, exp.BitwiseOr, exp.BitwiseXor):
        # En SQL Server, ``a & b + 1`` es ``(a & b) + 1``: sqlglot lo lee al revés.
        if source == "sqlserver" and isinstance(
            node.expression, (exp.Add, exp.Sub, exp.Mod, *_BITWISE, exp.BitwiseAnd)
        ):
            raise NotTranslatable("una operación de bits")
    unsigned = (_Type.TINYINT, _Type.UTINYINT)
    if any(source == "sqlserver" and type_of(unparen(node.this)) in unsigned for node in tree.find_all(exp.BitwiseNot)):
        raise NotTranslatable("una operación de bits")
    if any(tree.find_all(exp.BitwiseRightShift)):  # con un negativo, unos motores conservan el signo y otros no
        raise NotTranslatable("una operación de bits")
    if (target == "oracle" or source in _MYSQL) and any(tree.find_all(*_BITWISE)):
        raise NotTranslatable("una operación de bits")
    for node in reversed(list(tree.find_all(exp.BitwiseAnd, *_BITWISE))):
        if source in _MYSQL and not any(
            isinstance(item, exp.Literal) and item.is_int for item in (unparen(node.this), unparen(node.expression))
        ):
            raise NotTranslatable("una operación de bits")  # con dos negativos sería otro número
        if target == "oracle":
            node.replace(target_sql("BITAND({0}, {1})", unparen(node.this), unparen(node.expression), like=node))
        elif target in _MYSQL:
            node.replace(target_sql("CAST({0} AS SIGNED)", node, like=node))


__all__: list[str] = ["bitwise", "mariadb_operators", "missing_functions"]
