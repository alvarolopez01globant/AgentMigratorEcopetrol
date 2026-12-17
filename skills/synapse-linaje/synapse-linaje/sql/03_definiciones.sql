-- SQL de vistas, procedimientos y funciones del esquema (base para extraer lecturas y escrituras).
-- Parámetros: {esquemas}
SELECT s.name + '.' + o.name AS objeto, o.type_desc, o.modify_date, m.definition
FROM sys.sql_modules m
JOIN sys.objects o ON o.object_id = m.object_id
JOIN sys.schemas s ON s.schema_id = o.schema_id
WHERE s.name IN ({esquemas});
