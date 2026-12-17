-- Columnas y tipos de tablas y vistas del esquema (estructura, no datos).
-- Parámetros: {esquemas}
SELECT s.name AS esquema, o.name AS objeto, o.type_desc, c.column_id, c.name AS columna,
       ty.name AS tipo, c.max_length, c.precision, c.scale, c.is_nullable
FROM sys.columns c
JOIN sys.objects o ON o.object_id = c.object_id
JOIN sys.schemas s ON s.schema_id = o.schema_id
JOIN sys.types ty ON ty.user_type_id = c.user_type_id
WHERE s.name IN ({esquemas}) AND o.type IN ('U','V')
ORDER BY s.name, o.name, c.column_id;
