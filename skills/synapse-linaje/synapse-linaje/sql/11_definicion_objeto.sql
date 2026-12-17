-- Definición de un objeto puntual de cualquier esquema
-- (p. ej. aud.talentohumano_uspReadFileOwners, el SP que lee el Lookup del ADF).
-- Parámetros: {objeto}
SELECT '{objeto}' AS objeto, OBJECT_DEFINITION(OBJECT_ID('{objeto}')) AS definition;
