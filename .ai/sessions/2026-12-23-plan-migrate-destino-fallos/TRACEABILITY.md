# TRAZABILIDAD

- **Sesión**: 2026-12-23-plan-migrate-destino-fallos
- **Skill**: new_feature. **Fases**: PLAN, AUDIT_PLAN, IMPLEMENT (librería, F0 a F6) y AUDIT_CODE. Rama `claude/migrate-destino-9-11-0-5385da`
- **Solicitud**: [00_REQUEST.md](00_REQUEST.md)

## Resumen de lo ejecutado

- Lectura, sin escribir, del plan, el modo seco y la aplicación fallida en la instancia local.
- Lectura del código de `migrate`, `metadata` y `connection`, y del flujo de aplicar en la web.
- Pruebas en contenedores propios: `errno 150`, permisos, bases visibles y borrado con ciclos en MariaDB, PostgreSQL, SQL Server y Oracle; causa real, continuar y borrado ordenado con los drivers de la librería en MariaDB y MySQL.
- Ampliación: crear la base con charset y collation. Probado en MariaDB, MySQL, PostgreSQL y SQL Server, con usuarios con y sin permiso.
- Segunda ampliación: charset y collation de las tablas. Probado en MariaDB, MySQL, PostgreSQL, SQL Server y Oracle, y en el planificador de la librería.
- PLAN y AUDIT_PLAN se cerraron sin cambiar código.
- IMPLEMENT de la librería (L1 a L11): F0 en rojo; claves externas y causa real (L2, L3, L5); omitir claves y resultado completo (L4, L7); `undo` (L6); bases del servidor y creación (L1, L8); charset y collation opcionales y comprobados (L9, L10); documentación (L11). La web (W1 a W8) no está hecha.
- Medido en `check_target` con 300 tablas (mediana, antes → ahora). Claves externas: MySQL 7,5 → 10,4 ms; MariaDB 5,7 → 7,4; PostgreSQL 6,6 → 12,5; SQL Server 7,3 → 9,6; Oracle 9,8 → 12,5. Sin claves externas no lee más.
- Medido con `validate_objects=True`, coste de charset y claves largas: MySQL +4,8 ms; MariaDB +8,4; PostgreSQL +0,5; SQL Server +10,3; Oracle +3,8.
- Revisión de seguridad del borrado y de la creación: sin hallazgos que corregir. Límites aceptados y documentados en la guía: vista sustituida, vistas ajenas inválidas, ventana mínima en Oracle, filas ocultas por políticas en SQL Server y Oracle.
- Comprobado: 40 planes guardados con la 9.9.0 y 40 con la 9.10.0 (20 pares de motores) cargan y dan el mismo SQL. Al revés, los 40 de esta versión sin `pg_collation` cargan en la 9.10.0.
- Auditoría del plan (otra sesión): L9 ya estaba cubierto. En L6 faltaba un caso: si el motor rechazaba el borrado por una referencia que la librería no veía, la otra tabla del ciclo se quedaba sin su clave y sin decirlo. Corregido: se vuelve a poner o se avisa.
- «Deshacer» pasa a ejecutar todo, reunir los fallos y borrar al final (cambio del usuario). La librería ya admitía posiciones con huecos; hay prueba en los cinco motores.
- Integración completa en los cinco motores y Oracle EXTENDED. Los dorados de `tests/fixtures/metadata_golden/` se han regenerado: solo añaden `ref_schema` a las claves. Los dos ficheros de volcado que crean bases se pasaron con el administrador del banco.

## Artefactos

| Artefacto | Estado |
|---|---|
| [01_PLAN.md](01_PLAN.md) | Emitido |
| [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md) | Emitido |

## Directrices para Futuras IAs

- **[migrate]**: el comentario `-- FK externa` forma parte de la sentencia y de `statements_sha256`. Cambiar su texto invalida los planes guardados.
- **[migrate]**: `errno 150` de MariaDB no distingue tabla inexistente de tipo distinto. `SHOW WARNINGS`, en la misma conexión y antes del `rollback`, sí.
- **[migrate]**: con `foreign_key_checks=0`, MariaDB borra una tabla referenciada desde otra base. No usarlo para deshacer.
- **[pruebas]**: las fixtures de `migrate_gate/` se generaron con el charset y la collation de 9.x; `_gate.text_options()` los indica. Así prueban que el cambio de valor por defecto no toca nada más.
- **[migrate]**: hasta la 9.10, con destino MariaDB o MySQL cada `CREATE TABLE` lleva charset y collation del plan; los de la base no influyen. Ningún motor los exige.
- **[migrate]**: en MariaDB y MySQL, un `CHARACTER SET` sin `COLLATE` toma la collation por defecto del servidor para ese charset, no la de la base ni la de la tabla.
- **[migrate]**: `_statements.py` es el punto canónico para numerar y clasificar las sentencias de un plan. Las posiciones empiezan en 1 y no cuentan las que solo llevan comentarios.
- **[migrate]**: `undo` decide por la posición aplicada: un `CREATE TABLE` aplicado demuestra que la tabla no existía. Una vista no: va con `CREATE OR REPLACE` (`CREATE OR ALTER` en SQL Server).
- **[migrate]**: el charset con el que se calculan los tamaños (`_sizing_charset`) no es el que se escribe: sin elegir ninguno se calcula con `utf8mb4`.
- **[migrate]**: en MariaDB una clave única larga pasa a `USING HASH`, salvo si lleva una columna `AUTO_INCREMENT`, que se rechaza.
- **[migrate]**: el driver `mariadb` da el número de error en `errno`, no en el texto del mensaje.
- **[pruebas]**: la integración de `migrate` no se debe lanzar a la vez que otra que use el mismo schema del banco: falla al azar por tablas ajenas. A solas pasa.
- **[metadata]**: `HAS_PERMS_BY_NAME` sobre el schema de otra base da 0 siempre en SQL Server; por eso `can_create` es `None`.
- **[metadata]**: MariaDB deja sin charset las collations `uca1400_*` en `information_schema.collations`; el nombre completo está en `COLLATION_CHARACTER_SET_APPLICABILITY.FULL_COLLATION_NAME`.

## Veredicto

GO_CONDICIONAL en la librería: sin publicar. Decisiones contestadas (ver 02_AUDIT_PLAN.md). La versión pasa a ser la 10.0.0 por M-11. Pendiente: publicar y la web (W1 a W8), con «Deshacer» marcado por defecto (M-5).
