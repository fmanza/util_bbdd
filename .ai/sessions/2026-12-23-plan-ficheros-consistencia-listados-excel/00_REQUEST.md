# SOLICITUD

## Metadatos de la sesión
- id: 2026-12-23-plan-ficheros-consistencia-listados-excel
- fecha: 2026-12-23
- rama: ninguna propia (librería en `release/9.9.1`, web en `release/3.13.1`; no se ha cambiado de rama)
- skill: refactor (tema 1) y new_feature (temas 2, 3 y 4)
- fase solicitada: PLAN y AUDIT_PLAN

## Solicitud original saneada
«Empezar con lo pendiente: dividir los ficheros grandes de la librería y la lectura consistente entre tablas en el volcado y Buscar los lugares donde sale mucha información de las tablas y usar el mecanismo que tiene actualmente Markdown, busqueda por testo o alfabético y buscar donde puede interesar poner la descarga de un Excel que no esté actualmente contemplado. PLAN Y AUDIT_PLAN. Pasar a otra sesión».

## Objetivo operativo de esta sesión
- Decidir qué ficheros grandes se dividen, por dónde y en qué orden.
- Diseñar la lectura consistente del volcado, con borrador de ADR.
- Inventariar los listados grandes y decidir dónde reutilizar el buscador y el índice por letra.
- Inventariar los Excel que hay y proponer los que faltan.

## Restricciones explícitas
- Solo PLAN y AUDIT_PLAN. Nada de código hasta la aprobación.
- «No inventes nada»: lo que no se pueda comprobar va como `PENDIENTE DE VERIFICAR`.
- «Importante todo lo que pueda estar en la api/librería que esté». La web solo fija versiones publicadas (ADR-006).
- «Toda mejora en rendimiento tienes que consultar conmigo, no des nada por sentado».
- «Cada módulo una única versión» era el criterio del plan anterior; aquí se plantea como decisión (G-1).
- Oracle RAC queda fuera.
- Commits, push, etiquetas y publicaciones, solo con autorización expresa.

## Resultado esperado
Plan general, un documento por tema con su AUDIT_PLAN, el borrador del ADR y las decisiones pendientes con recomendación.
