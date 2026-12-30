# Códigos de error

Desde 6.0.0, toda excepción de util_bbdd lleva `code` (identificador estable) y `params` (datos del error), para
componer el mensaje en otro idioma sin analizar el texto de `str(exc)`, que sigue en español. Los `ValueError`
y `TypeError` de validación son ahora `InvalidArgumentError` e `InvalidArgumentTypeError`, que **siguen siendo**
`ValueError` y `TypeError`: un `except ValueError` existente funciona igual.

```python
from util_bbdd.exceptions import DatabaseException

try:
    planner = MigrationPlanner("mariadb", "oracle", type_overrides={"DATETIME": "VARCHAR2(30)"})
except DatabaseException as exc:
    print(exc.code)    # MIGRATE_TYPE_OVERRIDE_INVALID
    print(exc.params)  # {'source_type': 'DATETIME', 'target_type': 'VARCHAR2(30)', ...}
```

Un código no cambia de significado entre versiones menores. Esta página la genera
`scripts/gen_error_codes.py` desde el código (`--check` en los tests): no se edita a mano.

## Códigos con parámetros

Los lanzan `raise` concretos. `params` lleva estas claves (si el código sale de varios sitios, alguna puede
faltar en uno de ellos: compruébala con `exc.params.get(...)`).

| `code` | Excepción | `params` | Módulo |
|---|---|---|---|
| `AUDIT_EVENT_DUPLICATE_ATTRIBUTES` | `InvalidArgumentError` | `names` | `util_bbdd.audit.events` |
| `AUDIT_EVENT_NEGATIVE` | `InvalidArgumentError` | `field`, `value` | `util_bbdd.audit.events` |
| `AUDIT_EVENT_TIMESTAMP_NAIVE` | `InvalidArgumentError` | `value` | `util_bbdd.audit.events` |
| `AUDIT_SINK_CLOSED` | `InvalidArgumentError` | `sink` | `util_bbdd.audit.sinks` |
| `BULK_AMBIGUOUS_COLUMN` | `InvalidArgumentError` | `candidates`, `column`, `table` | `util_bbdd.bulk._support.validation` |
| `BULK_AUTO_INCREMENT_NEEDS_ENGINE` | `InvalidArgumentTypeError` | — | `util_bbdd.bulk._support.auto_increment` |
| `BULK_CHUNKS_DISABLE_INDEXES_ALL` | `InvalidArgumentError` | — | `util_bbdd.bulk.crud` |
| `BULK_CONSTRAINTS_JOURNAL_PENDING` | `InvalidArgumentError` | `journal` | `util_bbdd.bulk._execution.parallel_loader` |
| `BULK_DATABASE_NAME_UNKNOWN` | `InvalidArgumentError` | — | `util_bbdd.bulk._support.sql_helpers` |
| `BULK_DISABLE_INDEXES_ALL_NEEDS_CONSTRAINTS` | `InvalidArgumentError` | — | `util_bbdd.bulk.crud`, `util_bbdd.bulk.options` |
| `BULK_DISABLE_INDEXES_ALL_WITH_ISOLATE` | `InvalidArgumentError` | — | `util_bbdd.bulk.crud`, `util_bbdd.bulk.options` |
| `BULK_ENGINE_REQUIRED` | `InvalidArgumentError` | — | `util_bbdd.bulk._support.validation` |
| `BULK_GENERAR_SQL_AND_DRY_RUN` | `InvalidArgumentError` | `method` | `util_bbdd.bulk.crud` |
| `BULK_IDENTITY_ALWAYS_NEEDS_OVERRIDE` | `InvalidArgumentError` | `columns` | `util_bbdd.bulk.crud` |
| `BULK_INCOMPLETE_PRIMARY_KEY` | `InvalidArgumentError` | `columns`, `table` | `util_bbdd.bulk._support.validation` |
| `BULK_ISOLATE_NEEDS_REJECTS_PATH` | `InvalidArgumentError` | — | `util_bbdd.bulk._support.rejects` |
| `BULK_ISOLATE_NEEDS_TRANSACTION` | `InvalidArgumentError` | — | `util_bbdd.bulk._support.rejects` |
| `BULK_KEY_NOT_A_NUMBER` | `InvalidArgumentError` | `columns`, `table` | `util_bbdd.bulk._support.coerce` |
| `BULK_NO_INSERT_COLUMNS` | `InvalidArgumentError` | `table` | `util_bbdd.bulk._support.validation` |
| `BULK_NO_PRIMARY_KEY_COLUMNS` | `InvalidArgumentError` | `table` | `util_bbdd.bulk._support.validation` |
| `BULK_NO_UPDATE_COLUMNS` | `InvalidArgumentError` | — | `util_bbdd.bulk._support.validation` |
| `BULK_PARTITION_COLUMN_MISSING` | `InvalidArgumentError` | `column` | `util_bbdd.bulk._execution.parallel_dispatch`, `util_bbdd.bulk._execution.range_partitioner` |
| `BULK_PARTITION_COLUMN_TYPE_UNSUPPORTED` | `InvalidArgumentTypeError` | `column`, `dtype` | `util_bbdd.bulk._execution.range_partitioner` |
| `BULK_PARTITION_RANGES_COUNT_MISMATCH` | `InvalidArgumentError` | `ranges`, `readers` | `util_bbdd.bulk._execution.range_partitioner` |
| `BULK_PARTITION_RANGES_OVERLAP` | `InvalidArgumentError` | `first`, `second` | `util_bbdd.bulk._execution.range_partitioner` |
| `BULK_PARTITION_RANGE_INVERTED` | `InvalidArgumentError` | `max`, `min` | `util_bbdd.bulk._execution.range_partitioner` |
| `BULK_PATH_SQL_REQUIRED` | `InvalidArgumentError` | — | `util_bbdd.bulk._support.validation` |
| `BULK_PG_COPY_FORMAT_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.bulk._execution.insert_strategies` |
| `BULK_REJECTS_OPTIONS_WITHOUT_ISOLATE` | `InvalidArgumentError` | — | `util_bbdd.bulk._support.rejects` |
| `BULK_REPEATED_TARGET` | `InvalidArgumentError` | `columns`, `table` | `util_bbdd.bulk._support.validation` |
| `BULK_REQUIRE_ATOMIC_NOT_SUPPORTED` | `InvalidArgumentError` | — | `util_bbdd.bulk._execution.parallel_loader` |
| `BULK_REQUIRE_ATOMIC_WITH_PERIODIC_COMMIT` | `InvalidArgumentError` | — | `util_bbdd.bulk.options` |
| `BULK_RETRY_BACKOFF_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.bulk.options` |
| `BULK_SESSION_TRANSACTION_LOST` | `DatabaseOperationError` | — | `util_bbdd.bulk._execution.session` |
| `CATALOG_PARAMSTYLE_INVALID` | `InvalidArgumentError` | `style` | `util_bbdd.managers._catalog_executor` |
| `CONNECTION_ASYNC_BUILDER_MISSING` | `InvalidArgumentError` | `db_type` | `util_bbdd.connection.factory` |
| `CONNECTION_CLOSE_MODE_INVALID` | `InvalidArgumentError` | `mode`, `supported` | `util_bbdd.connection.close` |
| `CONNECTION_DB_TYPE_UNSUPPORTED` | `InvalidArgumentError` | `db_type` | `util_bbdd.connection.builder` |
| `CONNECTION_INIT_COMMAND_CONFLICT` | `InvalidArgumentError` | `db_type`, `param` | `util_bbdd.connection.config` |
| `CONNECTION_INIT_COMMAND_MULTIPLE_STATEMENTS` | `InvalidArgumentError` | `db_type`, `param` | `util_bbdd.connection.config` |
| `CONNECTION_ORACLE_CLIENT_PATH_MISSING` | `InvalidArgumentError` | — | `util_bbdd.connection.oracle.connection_oracle`, `util_bbdd.connection.oracle.pool_connection_oracle` |
| `CONNECTION_ORACLE_SERVICE_MISSING` | `InvalidArgumentError` | — | `util_bbdd.connection.config`, `util_bbdd.connection.oracle._dsn` |
| `CONNECTION_PARAMS_MISSING` | `InvalidArgumentError` | `db_type`, `issues`, `missing` | `util_bbdd.connection.spec` |
| `CONNECTION_PARAMS_ONE_OF` | `InvalidArgumentError` | `db_type`, `issues`, `params`, `present` | `util_bbdd.connection.spec` |
| `CONNECTION_PARAM_ABOVE_MAXIMUM` | `InvalidArgumentError` | `db_type`, `issues`, `max`, `param` | `util_bbdd.connection.spec` |
| `CONNECTION_PARAM_BELOW_MINIMUM` | `InvalidArgumentError` | `db_type`, `issues`, `min`, `param` | `util_bbdd.connection.config`, `util_bbdd.connection.spec` |
| `CONNECTION_PARAM_CONFLICT` | `InvalidArgumentError` | `db_type`, `issues`, `param`, `replacement` | `util_bbdd.connection.migrate_params` |
| `CONNECTION_PARAM_INVALID` | `InvalidArgumentError` | `db_type`, `issues`, `oracle_client_mode`, `param`, `supported`, `value` | `util_bbdd.connection._tls`, `util_bbdd.connection.config`, `util_bbdd.connection.spec` |
| `CONNECTION_PARAM_MISSING` | `InvalidArgumentError` | `db_type`, `issues`, `param` | `util_bbdd.connection.config`, `util_bbdd.connection.spec` |
| `CONNECTION_PARAM_NOT_APPLICABLE` | `InvalidArgumentError` | `db_type`, `issues`, `param`, `when` | `util_bbdd.connection.spec` |
| `CONNECTION_PARAM_NOT_BOOLEAN` | `InvalidArgumentError` | `db_type`, `issues`, `param` | `util_bbdd.connection.config`, `util_bbdd.connection.spec` |
| `CONNECTION_PARAM_NOT_INTEGER` | `InvalidArgumentError` | `db_type`, `param` | `util_bbdd.connection.config` |
| `CONNECTION_PARAM_NOT_NUMERIC` | `InvalidArgumentError` | `db_type`, `param` | `util_bbdd.connection.config` |
| `CONNECTION_PARAM_REMOVED` | `InvalidArgumentError` | `db_type`, `issues`, `param` | `util_bbdd.connection.spec` |
| `CONNECTION_PARAM_RENAMED` | `InvalidArgumentError` | `db_type`, `issues`, `param`, `replacement` | `util_bbdd.connection.spec` |
| `CONNECTION_PARAM_REQUIRES` | `InvalidArgumentError` | `db_type`, `issues`, `params`, `when` | `util_bbdd.connection.spec` |
| `CONNECTION_PARAM_SUPERSEDED` | `InvalidArgumentError` | `db_type`, `issues`, `param`, `replacement` | `util_bbdd.connection.migrate_params` |
| `CONNECTION_PARAM_UNKNOWN` | `InvalidArgumentError` | `db_type`, `issues`, `param`, `params`, `valid` | `util_bbdd.connection.params`, `util_bbdd.connection.spec` |
| `CONNECTION_REQUIRED` | `InvalidArgumentError` | — | `util_bbdd.connection.mariadb._variables` |
| `CONNECTION_TLS_FILES_UNUSED` | `InvalidArgumentError` | `db_type`, `files`, `mode` | `util_bbdd.connection._tls` |
| `DOC_BATCH_WINDOW_INVALID` | `DocumentationConfigError` | `value` | `util_bbdd.doc.database_documentation` |
| `DOC_EXCEL_TEMPLATE_INVALID` | `DocumentationConfigError` | `file` | `util_bbdd.doc.infrastructure.renderers.excel_template` |
| `DOC_EXCEL_TEMPLATE_NOT_FOUND` | `DocumentationConfigError` | `file` | `util_bbdd.doc.application.use_cases.documentation_orchestrator` |
| `DOC_EXCEL_TEMPLATE_NO_SHEETS` | `DocumentationConfigError` | `file` | `util_bbdd.doc.infrastructure.renderers.excel_template` |
| `DOC_EXCEL_TEMPLATE_THEME_FILES` | `DocumentationConfigError` | `file` | `util_bbdd.doc.infrastructure.renderers.excel_template` |
| `DOC_FORMATS_EMPTY` | `InvalidArgumentError` | — | `util_bbdd.doc.infrastructure.runtime.output_runtime` |
| `DOC_FORMATS_NOT_A_LIST` | `InvalidArgumentTypeError` | — | `util_bbdd.doc.infrastructure.runtime.output_runtime` |
| `DOC_FORMAT_UNSUPPORTED` | `DocumentationConfigError`, `InvalidArgumentError` | `format`, `supported` | `util_bbdd.doc.application.use_cases.documentation_orchestrator`, `util_bbdd.doc.infrastructure.runtime.output_runtime` |
| `DOC_HEADERS_FILE_INVALID` | `InvalidArgumentError` | `error` | `util_bbdd.doc.infrastructure.runtime.headers_runtime` |
| `DOC_MERMAID_JS_EXCLUSIVE` | `DocumentationConfigError` | — | `util_bbdd.doc.application.use_cases.documentation_orchestrator` |
| `DOC_MERMAID_JS_NOT_FOUND` | `DocumentationConfigError` | `file` | `util_bbdd.doc.application.use_cases.documentation_orchestrator` |
| `DOC_MERMAID_JS_REF_INVALID` | `DocumentationConfigError` | `reason`, `value` | `util_bbdd.doc.application.use_cases.documentation_orchestrator` |
| `DOC_MKDOCS_YML_REMOVED` | `DocumentationConfigError` | `replacement` | `util_bbdd.doc.infrastructure.renderers.shared.print_config_manager` |
| `DOC_PATH_OUTSIDE_OUTPUT` | `InvalidArgumentError` | `path` | `util_bbdd.doc.infrastructure.renderers.markdown._writer` |
| `DOC_PREVIOUS_ENGINE_MISMATCH` | `DocumentationConfigError` | `current`, `previous` | `util_bbdd.doc.infrastructure.renderers.markdown._changes` |
| `DOC_PREVIOUS_NOT_A_CATALOG` | `DocumentationConfigError` | `file`, `format` | `util_bbdd.doc.infrastructure.renderers.markdown._changes` |
| `DOC_PREVIOUS_NOT_FOUND` | `DocumentationConfigError` | `folder` | `util_bbdd.doc.infrastructure.renderers.markdown._changes` |
| `DOC_PREVIOUS_TOO_LARGE` | `DocumentationConfigError` | `file`, `max_bytes` | `util_bbdd.doc.infrastructure.renderers.markdown._changes` |
| `DOC_PREVIOUS_UNREADABLE` | `DocumentationConfigError` | `error`, `file` | `util_bbdd.doc.infrastructure.renderers.markdown._changes` |
| `DOC_PREVIOUS_VERSION_UNSUPPORTED` | `DocumentationConfigError` | `file`, `found`, `supported` | `util_bbdd.doc.infrastructure.renderers.markdown._changes` |
| `DOC_PRINT_CONFIG_NOT_A_DICT` | `InvalidArgumentTypeError` | — | `util_bbdd.doc.infrastructure.renderers.shared.print_config_manager` |
| `DOC_TRACE_MAP_EXTENSION` | `DocumentationConfigError` | `file` | `util_bbdd.doc.infrastructure.renderers.markdown._trace` |
| `DOC_TRACE_MAP_INVALID` | `DocumentationConfigError` | `errors`, `file` | `util_bbdd.doc.infrastructure.renderers.markdown._trace` |
| `DOC_TRACE_MAP_TOO_LARGE` | `DocumentationConfigError` | `file`, `max_bytes` | `util_bbdd.doc.infrastructure.renderers.markdown._trace` |
| `DOC_TRACE_MAP_UNREADABLE` | `DocumentationConfigError` | `error`, `file` | `util_bbdd.doc.infrastructure.renderers.markdown._trace` |
| `DOC_WORD_TEMPLATE_INVALID` | `DocumentationConfigError` | `file` | `util_bbdd.doc.infrastructure.renderers.word_template` |
| `DOC_WORD_TEMPLATE_MISSING_STYLES` | `DocumentationConfigError` | `file`, `styles` | `util_bbdd.doc.infrastructure.renderers.word_template` |
| `DOC_WORD_TEMPLATE_NOT_FOUND` | `DocumentationConfigError` | `file` | `util_bbdd.doc.application.use_cases.documentation_orchestrator`, `util_bbdd.doc.infrastructure.renderers.word_generator` |
| `DRIVER_CONFIG_FILE_INVALID` | `InvalidArgumentError` | `error` | `util_bbdd._drivers._config_loader` |
| `DUMP_BFILE_MODE_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_BFILE_READ_FAILED` | `DumpError` | `column`, `table` | `util_bbdd.dump._value_policies` |
| `DUMP_COLUMN_COLLISION` | `DumpError` | `source_columns`, `table`, `target_columns` | `util_bbdd.dump._column_match` |
| `DUMP_CONSISTENT_READ_LOST` | `DumpError` | — | `util_bbdd.dump._source_snapshot` |
| `DUMP_CONSISTENT_READ_UNAVAILABLE` | `DumpError` | `engine`, `reason` | `util_bbdd.dump._source_snapshot` |
| `DUMP_EMPTY_STRING_POLICY_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_EMPTY_STRING_TO_ORACLE` | `DumpError` | `column`, `table` | `util_bbdd.dump._value_policies` |
| `DUMP_INFINITY_VALUE` | `DumpError` | `column`, `table` | `util_bbdd.dump._value_policies` |
| `DUMP_JOURNAL_DATABASE_MISMATCH` | `InvalidArgumentError` | `engine_database`, `engine_server`, `journal`, `journal_database`, `journal_server` | `util_bbdd.dump._constraints` |
| `DUMP_JOURNAL_ENGINE_MISMATCH` | `InvalidArgumentError` | `engine_dialect`, `journal`, `journal_dialect` | `util_bbdd.dump._constraints` |
| `DUMP_JOURNAL_INVALID` | `InvalidArgumentError` | `error`, `journal` | `util_bbdd.dump._constraints` |
| `DUMP_MANAGE_INDEXES_ALL_NEEDS_TRUNCATE` | `InvalidArgumentError` | — | `util_bbdd.dump._models` |
| `DUMP_MANAGE_INDEXES_ALL_WITH_ISOLATE` | `InvalidArgumentError` | — | `util_bbdd.dump._models` |
| `DUMP_MAX_CHUNK_BYTES_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_NAN_POLICY_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_NAN_VALUE` | `DumpError` | `column`, `table` | `util_bbdd.dump._value_policies` |
| `DUMP_PARALLEL_PK_RANGES_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_POOL_TOO_SMALL` | `DumpError` | `capacity` | `util_bbdd.dump._concurrency` |
| `DUMP_READ_CONSISTENCY_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_ROW_COUNT_MODE_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_SAME_SOURCE_AND_TARGET` | `DumpError` | `tables` | `util_bbdd.dump.orchestrator` |
| `DUMP_SERVER_SIDE_COPY_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_SOURCE_TABLES_NOT_FOUND` | `DumpError` | `tables` | `util_bbdd.dump._catalog` |
| `DUMP_TABLES_AND_TABLE_FILTER` | `InvalidArgumentError` | — | `util_bbdd.dump._models` |
| `DUMP_TABLE_FILTER_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_TARGET_COLLISION` | `DumpError` | `tables`, `target` | `util_bbdd.dump._planning` |
| `DUMP_TIMEZONE_POLICY_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_TIME_OUT_OF_RANGE` | `DumpError` | `column`, `table` | `util_bbdd.dump._value_policies` |
| `DUMP_TYPE_CHECK_FAILED` | `DumpError` | `warnings` | `util_bbdd.dump.orchestrator` |
| `DUMP_TYPE_CHECK_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_UNSUPPORTED_COLUMNS_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `DUMP_ZERO_DATE_POLICY_INVALID` | `InvalidArgumentError` | `value` | `util_bbdd.dump._models` |
| `GRAPH_ATTRIBUTE_ORDER_INVALID` | `InvalidArgumentError` | `order`, `supported` | `util_bbdd.analysis.mermaid_er` |
| `GRAPH_COLUMN_MODE_INVALID` | `InvalidArgumentError` | `mode`, `supported` | `util_bbdd.analysis.graphviz_ext`, `util_bbdd.analysis.mermaid_er` |
| `GRAPH_DIRECTION_INVALID` | `InvalidArgumentError` | `direction`, `supported` | `util_bbdd.analysis.base` |
| `LOCALE_UNSUPPORTED` | `InvalidArgumentError` | `locale`, `supported` | `util_bbdd._core.i18n` |
| `MIGRATE_CHARSET_UNSUPPORTED` | `InvalidArgumentError` | `charset`, `supported` | `util_bbdd.migrate.charset` |
| `MIGRATE_COLLATION_CHARSET_MISMATCH` | `InvalidArgumentError` | `charset`, `collation`, `supported` | `util_bbdd.migrate.charset` |
| `MIGRATE_COLLATION_NOT_IN_MYSQL` | `InvalidArgumentError` | `collation`, `suggested` | `util_bbdd.migrate.charset` |
| `MIGRATE_COLLATION_UNSUPPORTED` | `InvalidArgumentError` | `collation`, `supported` | `util_bbdd.migrate.charset` |
| `MIGRATE_COLUMN_OVERRIDE_FK_COLUMN` | `InvalidArgumentError` | `column`, `key`, `table` | `util_bbdd.migrate._column_overrides` |
| `MIGRATE_COLUMN_OVERRIDE_INVALID` | `InvalidArgumentError` | `key`, `source_type`, `target_type`, `valid` | `util_bbdd.migrate._column_overrides` |
| `MIGRATE_COLUMN_OVERRIDE_KEY_INVALID` | `InvalidArgumentError` | `key`, `target_type` | `util_bbdd.migrate._column_overrides` |
| `MIGRATE_COLUMN_OVERRIDE_NOT_TEXT` | `InvalidArgumentTypeError` | `key`, `target_type` | `util_bbdd.migrate._column_overrides` |
| `MIGRATE_COLUMN_OVERRIDE_NO_CHOICES` | `InvalidArgumentError` | `key`, `source_type` | `util_bbdd.migrate._column_overrides` |
| `MIGRATE_COLUMN_OVERRIDE_UNKNOWN_COLUMN` | `InvalidArgumentError` | `key`, `schema` | `util_bbdd.migrate._column_overrides` |
| `MIGRATE_DATABASE_CHARSET_UNKNOWN` | `InvalidArgumentError` | `charset`, `supported` | `util_bbdd.migrate.databases` |
| `MIGRATE_DATABASE_COLLATION_UNKNOWN` | `InvalidArgumentError` | `collation` | `util_bbdd.migrate.databases` |
| `MIGRATE_DATABASE_COMBINATION_INVALID` | `InvalidArgumentError` | `charset`, `collation`, `collation_charset` | `util_bbdd.migrate.databases` |
| `MIGRATE_DATABASE_CREATE_FAILED` | `DatabaseOperationError` | `name` | `util_bbdd.migrate.databases` |
| `MIGRATE_DATABASE_ENGINE_UNSUPPORTED` | `InvalidArgumentError` | `engine`, `supported` | `util_bbdd.migrate.databases` |
| `MIGRATE_DATABASE_EXISTS` | `DatabaseOperationError` | `name` | `util_bbdd.migrate.databases` |
| `MIGRATE_DATABASE_NAME_INVALID` | `InvalidArgumentError` | `max_length`, `name` | `util_bbdd.migrate.databases` |
| `MIGRATE_DATABASE_NEEDS_CONNECTION` | `InvalidArgumentTypeError` | `type` | `util_bbdd.migrate.databases` |
| `MIGRATE_DATABASE_NOT_ALLOWED` | `DatabaseOperationError` | `name` | `util_bbdd.migrate.databases` |
| `MIGRATE_ENGINE_PAIR_UNSUPPORTED` | `InvalidArgumentError` | `source_engine`, `target_engine` | `util_bbdd.migrate.planner` |
| `MIGRATE_NUMBER_FALLBACK_INVALID` | `InvalidArgumentError` | `supported`, `value` | `util_bbdd.migrate.planner` |
| `MIGRATE_NUMERIC_FALLBACK_INVALID` | `InvalidArgumentError` | `supported`, `value` | `util_bbdd.migrate.planner` |
| `MIGRATE_ORACLE_IDENTITY_MODE_INVALID` | `InvalidArgumentError` | `mode`, `supported` | `util_bbdd.migrate.emitters.oracle`, `util_bbdd.migrate.planner` |
| `MIGRATE_ORACLE_LENGTH_SEMANTICS_INVALID` | `InvalidArgumentError` | `supported`, `value` | `util_bbdd.migrate.planner` |
| `MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID` | `InvalidArgumentError` | `supported`, `value` | `util_bbdd.migrate._compat.type_choices`, `util_bbdd.migrate.planner` |
| `MIGRATE_PLAN_EMITTER_NOT_SERIALIZABLE` | `InvalidArgumentTypeError` | `emitter`, `target_engine` | `util_bbdd.migrate.ir._serialization` |
| `MIGRATE_ROW_SIZE_POLICY_INVALID` | `InvalidArgumentError` | `supported`, `value` | `util_bbdd.migrate.planner` |
| `MIGRATE_SAME_ENGINE` | `InvalidArgumentError` | `engine` | `util_bbdd.migrate.planner` |
| `MIGRATE_SOURCE_ENGINE_UNSUPPORTED` | `InvalidArgumentError` | `engine`, `supported` | `util_bbdd.migrate.planner` |
| `MIGRATE_SOURCE_WITHOUT_METADATA` | `InvalidArgumentTypeError` | `type` | `util_bbdd.migrate.extractors._snapshot` |
| `MIGRATE_STORAGE_ENGINE_INVALID` | `InvalidArgumentError` | `engine` | `util_bbdd.migrate.charset` |
| `MIGRATE_TARGET_ENGINE_UNSUPPORTED` | `InvalidArgumentError` | `engine`, `supported` | `util_bbdd.migrate.planner` |
| `MIGRATE_TARGET_EXCEL_EMPTY` | `InvalidArgumentError` | — | `util_bbdd.migrate.reporters.excel` |
| `MIGRATE_TARGET_VERSION_INVALID` | `InvalidArgumentError` | `target_version` | `util_bbdd.migrate._compat.type_choices` |
| `MIGRATE_TEXT_NAME_INVALID` | `InvalidArgumentError` | `name` | `util_bbdd.migrate.charset` |
| `MIGRATE_TYPE_OVERRIDE_INVALID` | `InvalidArgumentError` | `source_engine`, `source_type`, `target_engine`, `target_type`, `valid` | `util_bbdd.migrate._compat.type_choices` |
| `MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED` | `InvalidArgumentError` | `source_types`, `target_type` | `util_bbdd.migrate.planner` |
| `MIGRATE_TYPE_OVERRIDE_NOT_TEXT` | `InvalidArgumentTypeError` | `source_type`, `target_type` | `util_bbdd.migrate._compat.type_choices` |
| `MIGRATE_TYPE_OVERRIDE_NO_CHOICES` | `InvalidArgumentError` | `available`, `source_engine`, `source_type`, `target_engine` | `util_bbdd.migrate._compat.type_choices` |
| `MIGRATE_UNDO_NEEDS_CONNECTION` | `InvalidArgumentTypeError` | `type` | `util_bbdd.migrate._undo` |
| `MIGRATE_UNDO_POSITION_INVALID` | `InvalidArgumentError` | `positions`, `total` | `util_bbdd.migrate._undo` |
| `MIGRATE_VALIDATE_VIEWS_NEEDS_TARGET` | `InvalidArgumentError` | `target_engine` | `util_bbdd.migrate.views.validation` |
| `MIGRATE_VIEW_STRATEGY_INVALID` | `InvalidArgumentError` | `strategy`, `supported` | `util_bbdd.migrate.views._dialects` |
| `OPTION_NOT_A_PATH` | `InvalidArgumentError` | `option`, `type` | `util_bbdd._core.validation.paths` |
| `OPTION_NOT_BOOL` | `InvalidArgumentError` | `option`, `value` | `util_bbdd.bulk.options` |
| `OPTION_NOT_NON_NEGATIVE_INT` | `InvalidArgumentError` | `option`, `value` | `util_bbdd.bulk._support.rejects`, `util_bbdd.bulk.options` |
| `OPTION_NOT_NON_NEGATIVE_INT_OR_NONE` | `InvalidArgumentError` | `option`, `value` | `util_bbdd.bulk._support.rejects` |
| `OPTION_NOT_POSITIVE_INT` | `InvalidArgumentError` | `option`, `value` | `util_bbdd._core.validation.chunk_size`, `util_bbdd.bulk._execution.insert_strategies`, `util_bbdd.bulk._execution.range_partitioner`, `util_bbdd.bulk.options`, `util_bbdd.metadata.snapshot_cache` |
| `OPTION_NOT_POSITIVE_INT_OR_NONE` | `InvalidArgumentError` | `option`, `value` | `util_bbdd._core.validation.batch_config`, `util_bbdd._core.validation.commit_cadence`, `util_bbdd.bulk.options`, `util_bbdd.executors._read_only` |
| `OPTION_VALUE_INVALID` | `InvalidArgumentError` | `option`, `supported`, `value` | `util_bbdd.bulk._support.rejects`, `util_bbdd.bulk._support.secondary_indexes`, `util_bbdd.bulk.options`, `util_bbdd.bulk.tabular` |
| `ORACLE_CLIENT_INIT_FAILED` | `ConnectionError` | `client_path` | `util_bbdd.connection.oracle._thick_mode` |
| `ORACLE_CLIENT_MODE_EFFECTIVE` | `InvalidArgumentError` | `db_type`, `issues`, `param`, `replacement` | `util_bbdd.connection.migrate_params` |
| `POOL_DB_TYPE_UNSUPPORTED` | `InvalidArgumentError` | `db_type` | `util_bbdd.factory.pool_factory` |
| `PROGRESS_NEGATIVE` | `InvalidArgumentError` | `field`, `value` | `util_bbdd.progress.events` |
| `QUERY_DB_TYPE_UNSUPPORTED` | `InvalidArgumentError` | `db_type`, `supported` | `util_bbdd.query.queries` |
| `QUERY_FILE_INVALID` | `InvalidArgumentError` | `error` | `util_bbdd.query.registry` |
| `READINESS_PURPOSE_INVALID` | `InvalidArgumentError` | `purpose`, `supported` | `util_bbdd.connection.performance_advisor` |
| `READ_ONLY_DB_TYPE_REQUIRED` | `InvalidArgumentError` | `supported` | `util_bbdd.executors._read_only` |
| `READ_ONLY_NOT_A_QUERY` | `InvalidArgumentError` | `db_type` | `util_bbdd.executors._read_only` |
| `READ_ONLY_PENDING_CHANGES` | `DatabaseOperationError` | — | `util_bbdd.executors._transaction` |
| `SQL_READ_ONLY_ENGINE_UNSUPPORTED` | `InvalidArgumentError` | `engine` | `util_bbdd.validators.read_only` |
| `SQL_READ_ONLY_NOT_A_QUERY` | `InvalidArgumentError` | `node` | `util_bbdd.validators.read_only` |
| `SQL_READ_ONLY_PARSE_ERROR` | `InvalidArgumentError` | — | `util_bbdd.validators.read_only` |
| `SQL_READ_ONLY_SINGLE_STATEMENT` | `InvalidArgumentError` | `count` | `util_bbdd.validators.read_only` |
| `SQL_READ_ONLY_SQLGLOT_MISSING` | `DriverNotFoundError` | — | `util_bbdd.validators.read_only` |
| `STORAGE_INVENTORY_UNSUPPORTED` | `InvalidArgumentError` | `db_type` | `util_bbdd.metadata.storage` |
| `STORAGE_TABLESPACE_REQUIRED` | `InvalidArgumentError` | `db_type` | `util_bbdd.metadata.storage` |
| `TABLE_FILTER_NOT_A_DICT` | `InvalidArgumentError` | `key` | `util_bbdd.metadata.table_filter` |
| `TABLE_FILTER_NOT_A_LIST` | `InvalidArgumentError` | `key` | `util_bbdd.metadata.table_filter` |
| `TABLE_FILTER_NO_MATCH` | `InvalidArgumentError` | `exclude`, `include`, `schema` | `util_bbdd.analysis.base`, `util_bbdd.migrate.planner` |
| `TABLE_FILTER_PATTERN_INVALID` | `InvalidArgumentError` | `key`, `max_length`, `value` | `util_bbdd.metadata.table_filter` |
| `TABLE_FILTER_PATTERN_NOT_TEXT` | `InvalidArgumentError` | `key`, `value` | `util_bbdd.metadata.table_filter` |
| `TABLE_FILTER_TOO_MANY_PATTERNS` | `InvalidArgumentError` | `key`, `max` | `util_bbdd.metadata.table_filter` |
| `TABULAR_EXTRA_FIELDS` | `InvalidArgumentError` | `fields`, `header` | `util_bbdd.bulk.tabular` |
| `TLS_VALIDATION_DRIVER_DEFINED` | `InvalidArgumentError` | `db_type`, `issues`, `param`, `replacement` | `util_bbdd.connection.migrate_params` |
| `VALIDATOR_DB_TYPE_UNSUPPORTED` | `InvalidArgumentError` | `db_type` | `util_bbdd.validators` |

## Detalle de `DOC_TRACE_MAP_INVALID`

`params["errors"]` lista todos los errores del contenido del mapa de trazabilidad (6.1.0), cada uno como
`{"code": ..., "params": {...}}`. `where` es la ruta del valor dentro del mapa (`tables.PEDIDOS.columns.ID`).

| `code` | `params` |
|---|---|
| `TRACE_MAP_NOT_STRING` | `where` |
| `TRACE_MAP_NOT_STRING_LIST` | `where` |
| `TRACE_MAP_NOT_TABLE` | `where` |
| `TRACE_MAP_ROOT_NOT_TABLE` | — |
| `TRACE_MAP_UNKNOWN_FIELDS` | `allowed`, `fields`, `where` |
| `TRACE_MAP_UNKNOWN_SECTIONS` | `allowed`, `sections` |
| `TRACE_MAP_VERSION_UNSUPPORTED` | `version` |

## Códigos por clase

Los `raise` sin `code` llevan el de su clase (`default_code`: el nombre en mayúsculas con guiones bajos) y
`params` vacío. `category` (7.1.0) agrupa las clases en familias estables: `driver`, `timeout`, `config`,
`connection` y `other`; una subclase hereda la de su clase base.

| `code` | Excepción | `category` | Descripción |
|---|---|---|---|
| `AUDIT_CONFIG_ERROR` | `AuditConfigError` | `config` | Error en configuración de auditoría. |
| `AUDIT_DATA_ERROR` | `AuditDataError` | `other` | Error en datos de auditoría. |
| `AUDIT_ERROR` | `AuditError` | `other` | Excepción base para la auditoría de ``bulk`` (CSV de ``AuditManager``). |
| `AUDIT_EXPORT_ERROR` | `AuditExportError` | `other` | No se pudo escribir un informe de auditoría (p.ej. ``auditoria.xlsx`` abierto en Excel, disco lleno). |
| `AUDIT_FILE_ERROR` | `AuditFileError` | `other` | Error en archivo de auditoría. |
| `AUDIT_VALIDATION_ERROR` | `AuditValidationError` | `other` | Error en validación de parámetros. |
| `COMPARER_ERROR` | `ComparerError` | `other` | Excepción base para errores del módulo de comparación de esquemas. |
| `CONNECTION_ERROR` | `ConnectionError` | `connection` | Error en conexión a base de datos. |
| `DATABASE_CONFIGURATION_ERROR` | `DatabaseConfigurationError` | `connection` | Error en configuración de SyncDatabaseManager. |
| `DATABASE_EXCEPTION` | `DatabaseException` | `other` | Excepción base para todas las excepciones de util_bbdd. |
| `DATABASE_OPERATION_ERROR` | `DatabaseOperationError` | `other` | Error genérico en operación de base de datos. |
| `DDL_BUILD_ERROR` | `DDLBuildError` | `other` | Error constructuyendo sentencia DDL. |
| `DOCUMENTATION_CONFIG_ERROR` | `DocumentationConfigError` | `config` | Error en configuración del generador documental. |
| `DOCUMENTATION_ERROR` | `DocumentationError` | `other` | Excepción base para errores del módulo de documentación (doc/). |
| `DOCUMENTATION_RENDER_ERROR` | `DocumentationRenderError` | `other` | Error generando un documento de salida. |
| `DOC_GRAPHVIZ_FAILED` | `GraphvizRenderError` | `other` | Graphviz (``dot``) terminó con error o por una señal al dibujar un diagrama (7.1.0; util_bbdd_web G62). |
| `DRIVER_CONFIGURATION_ERROR` | `DriverConfigurationError` | `driver` | Error configurando driver. |
| `DRIVER_ERROR` | `DriverError` | `driver` | Error relacionado con drivers. |
| `DRIVER_NOT_FOUND_ERROR` | `DriverNotFoundError` | `driver` | Driver requerido no está instalado. |
| `DUMP_CONSTRAINT_ERROR` | `DumpConstraintError` | `other` | Error desactivando o reactivando constraints en la BD destino. |
| `DUMP_ERROR` | `DumpError` | `other` | Excepción base para errores del módulo de volcado de datos (dump/). |
| `DUMP_PLAN_CHANGED_ERROR` | `DumpPlanChangedError` | `other` | El volcado ya no es el revisado: ``DumpOrchestrator.run(expected_fingerprint=…)`` con otra huella (9.1.0). |
| `DUMP_REPORT_ERROR` | `DumpReportError` | `other` | Error generando el informe Excel de auditoría del volcado. |
| `INDEX_REBUILD_ERROR` | `IndexRebuildError` | `other` | No se pudo reconstruir un índice único o una PK desactivados con ``disable_indexes="all"`` (v3.3.0). |
| `INVALID_ARGUMENT_ERROR` | `InvalidArgumentError` | `config` | Un argumento o una opción de configuración no es válido (6.0.0). |
| `INVALID_ARGUMENT_TYPE_ERROR` | `InvalidArgumentTypeError` | `config` | Un argumento no es del tipo esperado (6.0.0). También es ``TypeError``; ver :class:`InvalidArgumentError`. |
| `INVALID_CONNECTION_CONFIG` | `InvalidConnectionConfig` | `config` | Configuración de conexión inválida. |
| `INVALID_DATABASE_TYPE` | `InvalidDatabaseType` | `config` | Tipo de base de datos no válido o no soportado. |
| `INVALID_QUERY_PARAMETERS` | `InvalidQueryParameters` | `config` | Parámetros de query inválidos. |
| `METADATA_ERROR` | `MetadataError` | `other` | Error en operación de metadatos. |
| `METADATA_FETCH_ERROR` | `MetadataFetchError` | `other` | Error obteniendo metadatos. |
| `METADATA_INTROSPECTION_ERROR` | `MetadataIntrospectionError` | `other` | Error obteniendo metadatos via SQLAlchemy Inspector. |
| `METADATA_NORMALIZATION_ERROR` | `MetadataNormalizationError` | `other` | Error normalizando metadatos. |
| `MIGRATION_PLAN_VALIDATION_ERROR` | `MigrationPlanValidationError` | `config` | ``MigrationPlan.from_dict`` no acepta los datos (v4.3.0). |
| `MIGRATION_STATEMENT_ERROR` | `MigrationStatementError` | `other` | Una sentencia de ``MigrationPlan.execute`` falló (v4.3.0; antes se lanzaba ``DatabaseOperationError``). |
| `OPERATION_CANCELLED_ERROR` | `OperationCancelledError` | `other` | Una operación larga se ha parado porque su ``CancellationToken`` se canceló (v4.1.0). |
| `PARALLEL_LOAD_ERROR` | `ParallelLoadError` | `other` | Alguna partición de una carga paralela de ``BulkCrud`` falló (v3.0.0, ``ParallelOptions``). |
| `POOL_CONNECTION_ERROR` | `PoolConnectionError` | `connection` | Error obteniendo/devolviendo conexión del pool. |
| `POOL_OPENING_ERROR` | `PoolOpeningError` | `connection` | ``SyncDatabaseManager`` no ha podido abrir el pool de conexiones (10.8.0). |
| `POOL_TIMEOUT_ERROR` | `PoolTimeoutError` | `timeout` | Timeout esperando conexión disponible del pool. |
| `QUERY_ERROR` | `QueryError` | `other` | Error en ejecución de query. |
| `QUERY_EXECUTION_ERROR` | `QueryExecutionError` | `other` | Error durante ejecución de query. |
| `QUERY_NOT_FOUND_ERROR` | `QueryNotFoundError` | `other` | Query no encontrada en el registry. |
| `QUERY_PARAMETER_ERROR` | `QueryParameterError` | `other` | Parámetro específico de query es inválido. |
| `QUERY_TIMEOUT_ERROR` | `QueryTimeoutError` | `timeout` | Query excedió timeout permitido. |
| `QUERY_VALIDATION_ERROR` | `QueryValidationError` | `other` | Error validando parámetros de query. |
| `SCHEMA_DIFF_VALIDATION_ERROR` | `SchemaDiffValidationError` | `other` | Error validando entrada o parámetros de comparación/reporte. |
| `VALIDATION_ERROR` | `ValidationError` | `config` | Error de validación. |
