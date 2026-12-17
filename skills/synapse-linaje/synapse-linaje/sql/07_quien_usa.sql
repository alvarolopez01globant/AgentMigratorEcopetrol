-- Qué módulos de TODA la base mencionan un objeto (búsqueda de invocadores y dependencias cruzadas).
-- Escapar el guion bajo en LIKE: 'NM[_]ACUMU'. Parámetros: {patron}
SELECT s.name + '.' + o.name AS objeto, o.type_desc, o.modify_date
FROM sys.sql_modules m
JOIN sys.objects o ON o.object_id = m.object_id
JOIN sys.schemas s ON s.schema_id = o.schema_id
WHERE m.definition LIKE '%{patron}%'
ORDER BY 1;
