-- Objetos de cualquier esquema cuyo nombre cumple un patrón (p. ej. '%NM[_]%', '%PLAN[_]R%').
-- Parámetros: {patron}
SELECT s.name AS esquema, o.name AS objeto, o.type_desc, o.create_date, o.modify_date,
       CASE WHEN et.object_id IS NULL THEN 0 ELSE 1 END AS externa, et.location
FROM sys.objects o
JOIN sys.schemas s ON s.schema_id = o.schema_id
LEFT JOIN sys.external_tables et ON et.object_id = o.object_id
WHERE o.name LIKE '{patron}'
ORDER BY 1, 2;
