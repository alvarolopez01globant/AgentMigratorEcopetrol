-- Cuántos objetos hay por esquema y tipo (tabla física, tabla externa, vista, procedimiento, función).
-- Parámetros: {esquemas}
SELECT s.name AS esquema,
       CASE WHEN et.object_id IS NOT NULL THEN 'EXTERNAL_TABLE' ELSE o.type_desc END AS tipo,
       COUNT(*) AS n
FROM sys.objects o
JOIN sys.schemas s ON s.schema_id = o.schema_id
LEFT JOIN sys.external_tables et ON et.object_id = o.object_id
WHERE s.name IN ({esquemas})
  AND o.type IN ('U','V','P','FN','IF','TF','ET')
GROUP BY s.name, CASE WHEN et.object_id IS NOT NULL THEN 'EXTERNAL_TABLE' ELSE o.type_desc END
ORDER BY 1, 2;
