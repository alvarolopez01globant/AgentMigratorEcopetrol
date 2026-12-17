-- Detalle de aud.FileOwners: objeto origen -> ruta destino en el lago (SinkFilePath).
-- Cruzar SinkFilePath con la location de las tablas externas (04).
-- Parámetros: {subprocesos}
SELECT Process, SubProcess, Owner, Source, SourceFilePath, SourceFileName, SourceFileExtension,
       SinkFilePath, SinkFileName, SinkFileExtension, IndRecordActive, IndFact, IndHist, Environment
FROM aud.FileOwners
WHERE SubProcess IN ({subprocesos})
ORDER BY SubProcess, Process, SourceFileName;
