# Contexto: Talento Humano (Ecopetrol) – de Synapse a Data Factory

Material de apoyo para el paso 4 del skill. Se armó con el análisis de los esquemas `Talento_Humano`, `Talento_Humano_UNIV` y `Talento_Humano_PR`.

## Ambientes

| | DEV | PRD |
|---|---|---|
| Synapse (SQL pool dedicado) | `dsaeuecpdevbigdatafab` / `DW-AEU-ECP-DEV-MAIN` | `dsaeuecpprdbigdatafab` / `DWAEUECPPRDMAIN` |
| Data Factory Talento Humano | `DF-AEU-ECP-DEV-THUMANO` (RG-AEU-ECP-DEV-TALENTOHUMANO) | `DF-AEU-ECP-PRD-THUMANO` (RG-AEU-ECP-PRD-TALENTOHUMANO) |
| Data Factory filiales (AUTF) | `DF-AEU-ECP-DEV-AUTF` (RG-AEU-ECP-DEV-AUTFILIALES) | `DF-AEU-ECP-PRD-AUTF` (RG-AEU-ECP-PRD-AUTFILIALES) |
| Data Lake (contenedor `raw`) | `dlaeuecpdevthumano` | `dlaeuecpprdthumano` |

Data sources de las tablas externas: `dlaeuecptalentomanagedidentity` y `dlaeuecptalentoautfmanagedidentity`, ambos con identidad administrada sobre el lago de Talento Humano.

## Cómo funciona la ingesta metadata-driven

1. Una actividad Copy carga la plantilla Excel de FileOwners en `aud.FileOwners`.
2. Un Lookup ejecuta `[aud].[talentohumano_uspReadFileOwners]` (o `..._AUTF`) con los parámetros `Environment`, `Process`, `SubProcess`, `Source`, `From` y `To`.
3. Un ForEach copia cada fila: el origen es `SourceFileName` (o `SourceColumnSelect`) y el destino es `raw/<SinkFilePath>/<SinkFileName>.<SinkFileExtension>`, normalmente parquet.
4. Las tablas `stg.*` son tablas externas sobre esa ruta. Si la `location` es la carpeta padre de `.../Hot` y `.../Cold`, la tabla lee las dos carpetas: la carga diaria y la histórica.

### De `Source` / `SubProcess` (FileOwners) al pipeline de ingesta (DF THUMANO)

| Source | SubProcess | Pipeline |
|---|---|---|
| SUCCESS_FACTORS | Talento_Humano | `Load_Data_SUCCES_FACTORS_RAW` |
| SUCCESS_FACTORS | Talento_Humano_Historia | `Load_Data_SUCCES_FACTORS_HIS_RAW` |
| SUCCESS_FACTORS | Talento_Humano_Maestras | `Load_Data_SUCCES_FACTORS_MAESTRAS_RAW` |
| SUCCESS_FACTORS | Talento_Humano_PerPerson | `Load_Data_SUCCES_FACTORS_RAW_PerPerson` |
| HANA | Talento_Humano | `Load_Data_HANA_RAW` |
| HANA_SEGUIFILIALES | Talento_Humano | `Load_Data_HANA_SEGUIFILIALES_RAW` |
| SFTP_SUCCESSFACTORS | Talento_Humano | `Load_Data_SFTP_RAW` |
| SFTP_COSTOS | Talento_Humano | `Load_Data_SFTP_RAW_COSTOS` |
| SUCCESS_FACTORS | Talento_Humano_AUTF | DF **AUTF**: `pl_mstr_AUTF_<filial>` › `pl_extr_succes_factors_<filial>`; la plantilla está en `raw/ECP/TALENTO_HUMANO_AUTF/GENERAL/CONFIG/` |

Linked services de origen:
- `ODATA_SUCCESSFACTORS` (OData)
- `REST_SUCCESSFACTORS_ECP` (REST)
- `HANA_CONSULTA_DMTALENTOHUMANO` y `SapHana_DM_SEGUIMIENTOFILIALES` (SAP HANA)
- `SFTP_SUCCESSFACTORS` (SFTP)

## Rutas que no salen de FileOwners

| Patrón de `location` | Quién la escribe |
|---|---|
| `ECP/TALENTO_HUMANO/GENERAL/SHAREPOINT/<carpeta>/sites/Proyecto_PR19/...` | `Load_Plan_Retiro_Sharepoint`: una actividad Copy por archivo desde SharePoint, con token de la actividad GetToken. El trigger `PLAN_RETIRO_DIARIO_SHAREPOINT` estaba **detenido** a dic-2026. |
| `ECP/TALENTO_HUMANO_AUTF/GENERAL/SUCCESSFACTORS/<FILIAL>/...` | Factory AUTF (ver la tabla anterior) |
| `ECP/TALENTO_HUMANO_AUTF/GENERAL/SHAREPOINT/...` | Ningún pipeline identificado en THUMANO ni en AUTF |
| `.../data_<guid>_<guid>` | Salida de un Data Flow o Spark, sin proceso identificado |

## Orquestación de SPs conocida

`Load_Plan_Retiro_Caracterizacion` (trigger `PLAN_RETIRO_DIARIO_CARACTERIZACION`, diario a las 05:30 UTC) ejecuta en orden:
1. `usp_Actualizar_Parametros`
2. `usp_Carga_Th_Caracterizacion`
3. `usp_Carga_Th_Caracterizacion_No_Pr`
4. `usp_Calculo_Th_Ingreso_Monetario`
5. `usp_Carga_Th_Renta_Ingreso_Monetario`
6. `usp_Calculo_Dim_Beneficiarios_Salud`
7. `usp_Carga_Dim_Beneficiario_Salud`

Ni ADF ni otro módulo invoca el simulador: `usp_Insert_Funcionarios_Retiro_Segmentado`, `usp_Carga_Dim_Integrantes_Renta`, `usp_Calculo_Th_Funcionarios_Retiro*` y `usp_Carga_Th_Calculos_*`.

## Trucos

- En `LIKE`, el guion bajo es comodín: escríbelo como `[_]` (`'%NM[_]%'`).
- `sys.external_tables` solo da la `location` relativa. La URL del lago está en `sys.external_data_sources.location`.
- Consola de Windows (cp1252): `synapse_query.py` ya fuerza UTF-8 en stdout. Si imprimes desde otro script, usa `sys.stdout.reconfigure(encoding="utf-8")`.
- Para saber si un pipeline corre en PRD, consulta el historial con la API de ARM `queryPipelineRuns` (POST, solo lectura). Las definiciones exportadas de ADF pueden contener secretos en texto plano: no las compartas.
