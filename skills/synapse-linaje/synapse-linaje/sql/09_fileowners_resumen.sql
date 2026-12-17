-- Configuración de ingesta metadata-driven del Data Factory (tabla aud.FileOwners): resumen.
-- Sin parámetros.
SELECT Process, SubProcess, Source, Environment,
       COUNT(*) AS n, SUM(CAST(IndRecordActive AS int)) AS activas
FROM aud.FileOwners
GROUP BY Process, SubProcess, Source, Environment
ORDER BY SubProcess, Process, Source;
