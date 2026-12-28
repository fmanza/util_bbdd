# Ejecución de Consultas

## 1. Descripción General

Permite lanzar consultas SQL sobre cualquier motor soportado (MariaDB, MySQL, PostgreSQL, Oracle, SQLite, SQL Server, HSQLDB) sin gestionar manualmente la conexión, el cursor ni la conversión del resultado. El consumidor elige entre ejecutar una consulta registrada por nombre o un SQL libre, y obtiene siempre un resultado normalizado en tipos estables.

Cubre tanto flujos síncronos (aplicaciones estándar, scripts, tests) como asíncronos (servidores web, pipelines concurrentes).

**Precondiciones:**

- Un gestor de BD (síncrono o asíncrono) configurado y conectado
- Para consultas por nombre: un fichero de queries propio (`queries_file` del gestor síncrono o, desde 9.0.0, del asíncrono); la librería no trae consultas registradas
- Los parámetros deben ser diccionario clave-valor o nulos; no se aceptan listas posicionales
- Timeout expresado en segundos o nulo para sin límite

## 2. Reglas de Negocio

| Regla | Descripción | Impacto si se viola |
|---|---|---|
| Queries por nombre requieren registro | La ejecución por nombre solo funciona si la query está en el registro | Error de query no encontrada en tiempo de ejecución |
| SQL libre no pasa por validación de registro | La ejecución con SQL libre acepta cualquier SQL; la corrección es responsabilidad del llamante | Errores de sintaxis o riesgo de inyección SQL |
| El resultado siempre es normalizado | Independientemente del driver, el normalizador convierte a tipos estables | Código frágil si se accede por índice de columna sin normalización |
| Timeout genera excepción | Si se supera el tiempo configurado se levanta error de timeout | Conexiones colgadas si no se gestiona la excepción |
| Conexión siempre se libera | El executor libera la conexión incluso si hay excepción | Agotamiento del pool si el executor no gestiona correctamente la liberación |

## 3. Casos de Uso

### Flujo principal

```mermaid
sequenceDiagram
    actor Usuario
    participant Ejecutor
    participant Registro
    participant Conexión
    participant Normalizador

    Usuario->>Ejecutor: Ejecutar query por nombre (nombre, motor, params)
    Ejecutor->>Registro: Resolver query por nombre y motor
    Registro-->>Ejecutor: SQL final con parámetros validados
    Ejecutor->>Conexión: Obtener conexión del proveedor
    Conexión-->>Ejecutor: Cursor activo
    Ejecutor->>Conexión: Ejecutar SQL
    Conexión-->>Ejecutor: Resultado crudo del driver
    Ejecutor->>Normalizador: Normalizar resultado
    Normalizador-->>Ejecutor: Lista de filas estables
    Ejecutor->>Conexión: Liberar conexión
    Ejecutor-->>Usuario: Filas normalizadas
```

### Flujos alternativos

**Consulta libre:** Con `execute_custom_*` el usuario proporciona el SQL directamente, sin pasar por el registro ni la validación de parámetros. Útil para queries ad-hoc o dinámicas.

**Timeout expirado:** Si la ejecución supera el límite de tiempo configurado, se lanza error de timeout y la conexión se libera igualmente.

**Límites y exclusiones:**

- Cada llamada confirma lo que escribe, o lo deshace si falla, salvo que haya una transacción abierta por el usuario, que no se toca ([reglas y excepciones](../api/query_execution.md#transacciones-y-confirmacion)). No agrupa varias llamadas por su cuenta
- Con `read_only=True`, la consulta libre va en una transacción de solo lectura que termina siempre en `rollback`. Si la conexión tiene cambios sin confirmar, la consulta se rechaza para no perderlos (salvo en SQL Server, en MariaDB síncrono y en otros casos en los que [no se pueden detectar](../api/query_execution.md#cambios-sin-confirmar-en-la-misma-conexion))
- No valida el SQL de consultas libres (para SQL escrito por personas existe `validate_read_only` en `util_bbdd.validators`, que se llama aparte). En Oracle, `read_only=True` rechaza lo que no sea `SELECT` o `WITH`
- No soporta ejecución batch (múltiples sentencias en un solo llamado)
- No incluye caché de resultados; cada llamada ejecuta contra la base de datos
- No transforma tipos de columna (fechas, decimales); el consumidor recibe tipos nativos del driver, salvo el `NUMBER` de Oracle, que llega como `Decimal` o `int` en lugar de `float` (desde 5.1.0)

## 4. Criterios de Aceptación

Derivados de los tests de los ejecutores de consultas.

| ID | Dado | Cuando | Entonces |
|---|---|---|---|
| AC-01 | Una consulta que no está en el registro del motor | Se ejecuta por su nombre | Error de query no encontrada |
| AC-02 | La base de datos falla al ejecutar SQL libre | Se ejecuta la consulta | Se lanza un error de operación y la conexión se libera igualmente |
| AC-03 | Una consulta que tarda más que el `timeout` indicado | Se ejecuta | Error de timeout y la conexión se libera |
| AC-04 | Falla el cierre del cursor después de leer las filas | Se ejecuta SQL libre | Se devuelven las filas leídas y la conexión se libera |
| AC-05 | El driver no devuelve filas (`None`) | Se normaliza el resultado de varias filas | Se obtiene una lista vacía |
| AC-06 | El driver devuelve una fila como lista | Se normaliza el resultado de una fila | Se obtiene una tupla |

## 5. Glosario y Términos

| Término | Definición |
|---|---|
| Query por nombre | Consulta SQL identificada por una clave string en el registro, en lugar de por su texto SQL literal |
| Query libre | Consulta SQL cuyo texto se proporciona directamente al executor, sin pasar por el registro |
| Normalización | Proceso de convertir el resultado crudo del driver a un formato de filas estable e independiente del motor |
