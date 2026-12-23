# SOLICITUD

- **Fecha**: 2026-12-23
- **Skill**: new_feature (solo PLAN y AUDIT_PLAN)

## Solicitud original

> Ejecución Aplicar migración DDL
>
> - Falló la sentencia 68: `-- FK externa: SURVEY_APLIC_CORE_AP_FK en SURVEY_APLICACIONENDPOINT referencia CORE_APLICACION (fuera del schema migrado) — verificar que existe`. `Can't create table … (errno: 150 "Foreign key constraint is incorrectly formed")`. Las sentencias anteriores quedaron aplicadas en el destino.
> - Permitir elegir el DataBase de destino, entre los que tiene disponible el usuario
> - Opción de parar o continuar si falla la creación
> - Permitir borrar lo creado si falla
>
> PLAN y AUDIT_PLAN

## Ampliación (2026-12-23)

> Incluir en el plan la posibilidad de crear el database con las opciones de Charset y Collation cuando sea necesario, si el usuario tiene permiso para ello.

## Segunda ampliación (2026-12-23)

> Incluir en el plan como opción el Charset y Collation cuando sea necesario en las tablas, si no se selecciona coge el de DataBase, revisar si algún motor lo pide obligatorio.

## Cambio en Deshacer (2026-12-23)

> Deshacer (eliminar), tiene que es como continuar para poder dar un informe completo pero eliminando lo realizado.

## Restricciones

- No se implementa nada hasta la aprobación.
- Lo que pueda estar en la librería, en la librería; la web es una capa fina y solo fija versiones publicadas (ADR-006).
- Cada módulo, una única versión.
- Toda decisión de rendimiento se consulta antes.
- Commits, publicaciones y despliegues, solo con autorización expresa.
