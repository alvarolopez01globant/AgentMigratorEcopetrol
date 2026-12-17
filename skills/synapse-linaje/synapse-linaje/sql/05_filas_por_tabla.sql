-- Filas por tabla desde las estadísticas de particiones (metadato: no lee datos).
-- SQL pool dedicado; requiere VIEW DATABASE STATE.
-- Parámetros: {esquemas}
SELECT s.name AS esquema, t.name AS tabla, SUM(ps.row_count) AS filas
FROM sys.tables t
JOIN sys.schemas s ON s.schema_id = t.schema_id
JOIN sys.pdw_table_mappings tm ON tm.object_id = t.object_id
JOIN sys.pdw_nodes_tables nt ON nt.name = tm.physical_name
JOIN sys.dm_pdw_nodes_db_partition_stats ps
  ON ps.object_id = nt.object_id AND ps.pdw_node_id = nt.pdw_node_id
 AND ps.distribution_id = nt.distribution_id AND ps.index_id < 2
WHERE s.name IN ({esquemas})
GROUP BY s.name, t.name
ORDER BY s.name, t.name;
