-- Tablas externas (PolyBase) con su ruta en el Data Lake, data source y formato.
-- Es el puente Synapse -> Data Lake -> pipeline de ingesta.
-- Parámetros: {esquemas_stg}
SELECT s.name + '.' + t.name AS tabla, et.location, ds.name AS data_source,
       ds.location AS ds_location, ff.name AS file_format, ff.format_type, t.create_date
FROM sys.external_tables et
JOIN sys.tables t ON t.object_id = et.object_id
JOIN sys.schemas s ON s.schema_id = t.schema_id
JOIN sys.external_data_sources ds ON ds.data_source_id = et.data_source_id
LEFT JOIN sys.external_file_formats ff ON ff.file_format_id = et.file_format_id
WHERE s.name IN ({esquemas_stg});
