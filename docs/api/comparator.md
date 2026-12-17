# Comparador de Esquemas

API para comparar estructuras entre dos bases de datos e introspeccionar diferencias.

---

## SchemaComparator

::: util_bbdd.comparar.comparator.SchemaComparator
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Modelos de resultado

Los modelos devueltos por `SchemaComparator.compare()`.

::: util_bbdd.comparar.models
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Protocolos

Contratos estructurales de `util_bbdd.comparar` para sustituir el comparador o añadir un reporter propio.

::: util_bbdd.comparar.contracts.SchemaComparatorProtocol
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.comparar.contracts.DiffReporterProtocol
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"
