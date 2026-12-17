-- Inventario de objetos del esquema con fechas de creación y modificación.
-- Parámetros: {esquemas}
SELECT s.name AS esquema, o.name AS objeto, o.type_desc,
       CASE WHEN et.object_id IS NULL THEN 0 ELSE 1 END AS externa,
       o.create_date, o.modify_date
FROM sys.objects o
JOIN sys.schemas s ON s.schema_id = o.schema_id
LEFT JOIN sys.external_tables et ON et.object_id = o.object_id
WHERE s.name IN ({esquemas})
  AND o.type IN ('U','V','P','FN','IF','TF','ET')
ORDER BY s.name, o.type_desc, o.name;
