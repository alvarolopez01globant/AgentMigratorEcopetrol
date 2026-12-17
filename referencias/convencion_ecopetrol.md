# 1. CONVENCIÓN DE NOMBRES DE ACTIVIDADES EN PIPELINES Y DATA FLOWS

## Tabla de contenido
1. Objetivo
2. Descripción de Pipelines y Data Flows.
3. Descripción de actividades.
4. Formato de Nombres
5. Principios Generales.
6. Errores Comunes Para Evitar
7. Convención de nombres
   1.1 Formato General Actividades:
   2.1 Prefijos para actividades en Data Pipeline
   3.1 Prefijos para actividades en Data Flows
   4.1 Descripciones
   5.1 Formato para Parámetros y Variables.
8. Consideraciones

## 1. Objetivo
Establecer un estándar de nomenclatura coherente y clara para las actividades de data pipelines y data flows en Microsoft Fabric, que facilite la comprensión, mantenimiento y trazabilidad del flujo de trabajo.

## 2. Descripción de Pipelines y Data Flows
Describir el flujo general del proceso que abarca el pipeline o el data flow. Explicar qué datos se manejan, las fuentes de datos y los destinos, así como las transformaciones o reglas de negocio involucradas.

**Ejemplo:**
*   **Pipeline:** `pl_data_clientes_incremental`
*   **Descripción:** "Pipeline para la carga incremental de datos de clientes desde la base de datos de producción a la capa Bronze del Lakehouse. Realiza validaciones y transformaciones antes de su almacenamiento."
*   **Data Flow:** `df trf ordenes`
*   **Descripción:** "Data flow que transforma los datos de pedidos, calculando el total por región y agrupando por fecha. Los datos procesados se escriben en la capa Silver."

## 3. Descripción de actividades
Detalles en la descripción de la actividad:
Describir claramente la acción realizada y el propósito de la actividad. Explicar cualquier parámetro o regla relevante que pueda afectar el flujo de trabajo.

**Ejemplo:**
*   **Actividad:** `CD_Bronze_To_Silver_Clientes`
*   **Descripción:** "Copia los archivos de la capa Bronze hacia la capa Silver para el conjunto de datos de Clientes. Incluye solo registros activos y realiza validaciones de calidad antes de la transferencia."

## 4. Formato de Nombres
**Propuesta:** `<Verbo>_<Objeto>_<Fuente/Destino>_<ContextoOpcional>`
*   **Verbo:** Describe la acción (Copy, Load, Transform, ForEach, etc.).
*   **Objeto:** Define qué se está manejando (File, Data, Rows, Table, etc.).
*   **Fuente/Destino:** Identifica de dónde viene o hacia dónde va la información.
*   **Contexto Opcional:** Detalles adicionales, como entidades específicas o condiciones.

## 5. Principios Generales
*   **Descriptivos:** Los nombres deben reflejar claramente lo que hace la actividad y el propósito de esta.
*   **Consistentes:** Todos los nombres deben seguir el mismo patrón, facilitando la lectura y comprensión.
*   **Cortos pero Informativos:** El nombre debe ser breve, pero contener suficiente información para comprender su propósito.
*   **Contextualizados:** Incluir información relevante sobre las fuentes, destinos o datos involucrados cuando sea necesario.

## 6. Errores Comunes Para Evitar
*   **Nombres Genéricos:** Evitar nombres como `Copy 1`, `Activity2`, que no aportan información significativa.
*   **Falta de Contexto:** Nombres como `ForEachl` o `JoinData` sin especificar qué se está iterando o uniendo.
*   **Uso Inconsistente de Capitalización:** Asegurarse de que todos los nombres usen un formato de capitalización consistente.
*   **Exceso de Abreviaturas:** No abusar de abreviaturas que puedan dificultar la comprensión del nombre.
*   **No Documentar:** Las actividades deben tener descripciones claras para explicar su propósito, especialmente en proyectos colaborativos.

## 7. Convención de nombres

### 1.1 Formato General Actividades:
Asegurarse de que todos los nombres de las actividades usen **Snake Title Case**, es una variante donde:
*   Snake Case introduce los guiones bajos como separadores.
*   Title Case capitaliza la primera letra de cada palabra.

### 2.1 Prefijos para actividades en Data Pipeline

| Actividad | Prefijo | Ejemplo Nombre | Descripción |
| :--- | :--- | :--- | :--- |
| Copy Data | CD | CD_Bronze_To_Silver_Customers | Copia datos de una fuente a un destino, normalmente entre capas del Lakehouse. |
| For Each | FE | FE_Files_Ingest_Bronze | Itera sobre una colección, ejecutando acciones para cada elemento. |
| Stored Procedure | SP | SP_Load Metadata | Ejecuta un procedimiento almacenado en una base de datos. |
| Wait | WT | WT_5s_Trigger_Sync | Pausa la ejecución por un tiempo específico o hasta que ocurra un evento. |
| Web Activity | WA | WA_Call_Api_Auth_Token | Realiza llamadas a APIs externas para enviar o recibir datos. |
| Set Variable | SV | SV_Load_Status_Flag | Asigna un valor a una variable dentro del pipeline. |
| Lookup | LK | LK_Config_Values | Busca valores en una fuente de datos para usarlos en el pipeline. |
| Execute Pipeline | EP | EP Load Incremental Bronze | Ejecuta otro pipeline desde el pipeline actual. |
| Filter | FL | FL Active Records_Customers | Filtra datos en función de condiciones específicas. |
| Data Flow | DF | DF_Transform_Orders_Aggregate | Define transformaciones complejas en datos, como unión, agregación o filtros. |
| If | IF | IF_Check_Data_Availability | Ejecuta acciones basadas en condiciones verdaderas o falsas. |
| Switch | SW | SW_Route_Based_On_Type | Define múltiples ramas de ejecución basadas en un valor. |
| Notebook | NB | NB_Transform_Sales_Data | Ejecuta código en un notebook para transformaciones personalizadas. |
| Get Metadata | GM | GM_Get_File_Properties | Recupera propiedades o información sobre un archivo o recurso. |
| Script | SC | SC_Clean_And_Enrich_Data | Ejecuta scripts personalizados, como Python o Spark, para procesar datos. |

### 3.1 Prefijos para actividades en Data Flows

| Actividad | Prefijo | Ejemplo Nombre | Descripción |
| :--- | :--- | :--- | :--- |
| Source | SRC | SRC_Read_Customers_File | Lee datos desde una fuente como archivos, bases de datos o APIs. |
| Aggregate | AGG | AGG_Sales_PerRegion | Agrupa y calcula datos como sumas, promedios o conteos. |
| Join | JOIN | JOIN_Customers_Orders | Combina datos de dos o más fuentes basándose en una clave común. |
| Derived Column | DC | DC_Transform_Columns | Crea columnas nuevas derivadas de otras existentes. |
| Filter | FL | FL_Filter_ActiveOrders | Excluye datos que no cumplen con una condición específica. |
| Sink | SNK | SNK_Write_To_Silver_Sales | Escribe datos transformados a un destino como una tabla o archivo. |
| Sort | ST | ST_Sort_Orders_ByDate | Ordena los datos en función de una o más columnas. |
| Union | UN | UN Union Sales 2020 2021 | Combina datos de múltiples fuentes con la misma estructura. |

### 4.1 Descripciones
Usar oraciones claras y completas, explicando el propósito de la actividad. Ejemplo para `cp_data_orders`:
*   **Descripción:** "Copia la tabla de pedidos de la base de datos SQL de origen a la capa Bronze del Lakehouse."
En cada actividad, agregar comentarios detallados si el nombre no es suficiente. Ejemplo: En un For Each, incluir en los comentarios qué elementos del array están siendo procesados.

### 5.1 Formato para Parámetros y Variables
Para los parámetros y variables en pipelines y data flows de Microsoft Fabric, utilizar un prefijo que los identifique claramente y los distinga de otros elementos. Usar snake_case en minúsculas:
*   **Parámetros:** Prefijo `param_` seguido de un nombre descriptivo. Ejemplo: `param_start_date`, `param_table_name`.
*   **Variables:** Prefijo `var_` seguido de un nombre descriptivo. Ejemplo: `var_file_path`, `var_row_count`.

## 8. Consideraciones
*   **Nombramiento Consistente:** Usar prefijos y nombres descriptivos para cada tipo de actividad en pipelines y data flows.
*   **Descripciones Detalladas:** Asegurarse de que tanto las actividades como los objetos principales tengan descripciones claras y completas que expliquen el flujo de trabajo.
*   **Estándares de Documentación:** Mantener las descripciones actualizadas y alineadas con el objetivo de integración y transformación de datos.

---

# 2. CONVENCIÓN DE NOMBRES LAKEHOUSE

## Contenido
1. Lakehouse Bronze (Estructura de Carpetas, Convención Nombrado de archivos)
2. Flujo de Carga - Bronze
3. Nombrado de Esquemas
4. Nombrado Tablas - Silver
5. Nombrado Tablas - Gold
6. Nombrado de campos
7. Auditoría (Archivos de configuración y homologación, Campos de auditoría, Campos monitoreo)

## 01. Lakehouse Bronze - Estructura Carpetas
*   /Empresa - Ecopetrol
*   /Sistema Fuente - AVM
*   /Tipo de entidad - Tablas, Vistas, Consultas, Archivos Fuente, Archivos Convertidos, Archivos Configuracion
*   /Nombre entidad - Clientes
*   /Tipo de carga - Inicial, Incremental
*   /Partición de fechas - 2025/01/29
*   `clientes_inicial_20250129_00001.parquet`

**Ejemplo Estructura:**
> Empleados > Inicial > 2025 > 01 > 29
ArchivosFuente > Tablas, Vistas

## Nombrado de archivos Lakehouse Bronze
Consideraciones en la convención de nombre de los archivos:
*   La nomenclatura debe tener todo el texto en minúscula. Ejemplo: `empleados`
*   La separación entre palabras debe usar el separador: "_". Ejemplo: `detalle_facturas`

La nomenclatura para ser usada en el nombramiento de los objetos en el lakehouse de la capa Bronce contiene la siguiente estructura: `{nombre_entidad}_{tipo_carga}_{particion_fecha_carga}`
*   `{nombre_entidad}`: Tabla o flujo específico, e.g., ventas, clientes.
*   `{tipo_carga}`: Indica si es incremental o inicial.
*   `{particion_fecha_carga}`: generar partición por Fecha de cargue en formato YYYYMMDD.

Ejemplos:
*   `detalle_facturas_inicial_20250115_00000.parquet`
*   `detalle_facturas_incremental_20250115_00000.parquet`

## 02. Flujo de carga - capa Bronze
*   **Opción 1:** Bases de datos (SQL server, Oracle, SAP) -> Pipeline -> Archivos parquet (Tablas, Vistas, Consultas).
*   **Opción 2:** Archivos (json, xml, xlsx, txt) -> Pipeline -> Archivos originales -> Pipeline/Notebook (Calidad de carga datos) -> Archivos convertidos (parquet) -> Lakehouse Bronze.

## 03. Nombrado de esquemas
Consideraciones:
*   Uso de minúscula en el nombramiento.
*   Uso del separador "-" entre palabras de "dominio" y "subdominio".
*   Uso de abreviado de las palabras claves de negocio al momento de nombramiento.

**Silver:**
*   `dominio` (ejemplo: `talentohumano`)
*   `dominio-subdominio` (ejemplo: `talentohumano-viajes`)

**Gold:**
*   `dominio-subdominio` (ejemplo: `talentohumano-viajes`)
*(Importante: El nombramiento se debe realizar en cada capa del workspace).*

## 04. Nomenclatura Tablas Lakehouse Silver
Consideraciones:
*   Texto en minúscula.
*   Separación con "_".
*   Uso del plural para objetos/entidades (Ejemplo: `ventas`, no `venta`).

**Estructura:** `{nombre_entidad}`
*   Ejemplos: `detalle_facturas`

## 05. Nomenclatura Tablas Lakehouse Gold
Consideraciones:
*   Adicionar prefijos `tb_` y `vw_` para tablas o vistas usadas en modelamiento en Power BI.
*   Adicionar prefijos `th_` y `dim_` para tablas de hechos y dimensiones en un DataMart.
*   Texto en minúscula, separación con "_", uso del plural.

**Ejemplos:**
*   Modelo de datos: `tb_contratosggo`, `vw_contratosggo`
*   DataMart: `dim_empleados`, `th_plantareal`

## 06. Nomenclatura campos
*   Uso de minúscula.
*   Usar separador "_" entre palabras claves.
*   Para los campos tipo "id" agregar la abreviación "gen" para indicar que es autogenerado. Ejemplo: `id_gen_productos`.

## 07. Archivos de configuración / homologación
Se guarda en silver y se aplica en esa misma capa.

*   **Archivos de Configuración (Lakehouse Bronze):**
    *   /Empresa - Ecopetrol -> /Sistema Fuente - AVM -> /Tipo de entidad - Archivos Configuracion
    *   Formato: `{sistema_fuente}_{config}_{tipo_fuente}` (ej: `avm_config_bd.json`)
*   **Archivos de Homologación (Lakehouse Silver):**
    *   En apartado de Files. /Empresa -> /Sistema -> /Entidad
    *   Formato: `{sistema_fuente}_{hom}_{entidad}` (ej: `avm_hom_empleados.xlsx`)

## Nombrado de campos auditoria
Campos requeridos en las entidades creadas en las capas "silver" y "gold":
*   `fecha_creacion`
*   `fecha_actualizacion`
*   `nombre_proceso` (de la capa)

## Monitoreo de procesos
Generación de tabla/archivo de logs para el monitoreo de procesos. Campos mínimos:
*   Nombre pipeline
*   Fecha Inicio proceso
*   Fecha Fin proceso
*   Estado
*   Mensaje de error (en caso de falla)
*   Número de registros (según aplique)

---

# 3. CONVENCIÓN DE NOMBRES MICROSOFT FABRIC

## Contenido
1. Nombrado de Workspace
2. Nombrado de Carpetas
3. Estructura de carpetas
4. Data Flows
5. Pipelines
6. Notebooks
7. Lakehouse (Nombrado, Archivos, Estructura)
*   (También abarca Eventhouse, Eventstream y APIs).

## 01. Nombrado de Workspace
**Estructura:** `WS-FB-Dominio-Ambiente-Subdominio-Capa` (Ej: `WS-MF-Ref-DEV-OperacionRefineria-gld`)
*   **Prefijos:** `WS` (Workspace), `FB` (Microsoft Fabric).
*   **Dominio:** Área de negocio (ventas, finanzas).
*   **Ambiente:** `DEV`, `QA`, `PRD`.
*   **Subdominio:** División específica (pedidos, clientes).
*   **Capa:** `gld` (solo para espacios de trabajo Gold).

## 02. Nombrado de Carpetas
Objetivo: clasificar y agrupar servicios (DataFlows, Pipelines, Lakehouse, Notebooks, Dashboard).
*   Usar **UpperCamelCase** (primera letra de cada palabra en mayúscula). Ejemplo: `MiBlog DeDesarrollo`.

## 03. Estructura de carpetas
Define cómo organizar los artefactos a través de las capas Bronze, Silver y Gold.

| Layer | Source System | Item Type | Item |
| :--- | :--- | :--- | :--- |
| **Ingesta** | AVM, BDP, SAP4Hana, Salesforce, LabVantage | DataFlows, Notebooks, Pipelines | df_sap_equipos, pl_extr_equipos |
| | Lakehouse | Lakehouse | lh_brz_dominio_subdominioabreviado |
| **Preparación Análisis** | AVM, BDP, SAP4Hana, Salesforce, LabVantage | DataFlows, Notebooks, Pipelines | df_sap_equipos, pl_extr_equipos |
| | Lakehouse | Lakehouse | lh_slv_dominio_subdominioabreviado |
| | N/A | Warehouse | |
| | Lakehouse | Lakehouse | lh_gld_dominio_subdominioabreviado |
| **Visualización** | Dashboard / Report | Dashboard / Report | |

## Nombrado de Items (Regla General)
**Snake case:** convención con palabras separadas por barra baja y minúsculas (ej. `mi_blog_de_desarrollo`).

## 04. Data Flows
**Estructura:** `df_datasource_dataset`
*   `df`: indica Data Flow.
*   `datasource`: Sistema origen (ej. `adl`, `syn`).
*   `dataset`: Nombre del recurso/tabla/archivo.

## 05. Pipelines
**Estructura:** `pl_proceso_dataset`
*   `pl`: indica Pipeline.
*   `proceso`: `data` (movimiento), `trf` (transformación), `mstr` (maestro/orquestador), `otr` (otros).
*   `dataset`: Recurso conectado.
*   Ejemplo: `pl_data_equipos`

## 06. Notebooks
**Estructura:** `nb_proceso_dataset`
*   `nb`: indica Notebook.
*   `proceso`: `data`, `trf`, `mstr`, `otr`.
*   `dataset`: Nombre del recurso o extensión (ej. `sales_orders`, `csv_finanzas`).

## 07. Lakehouse
**Estructura Nombrado:** `lh_capa_dominio_AbreviaturaSubdominio`
*   `lh`: indica Lakehouse.
*   `capa`: `brz` (Bronze), `slv` (Silver), `gld` (Gold).
*   `dominio`: Área de negocio.
*   `Subdominio`: División específica.

**Convención para archivos en Lakehouse:**
*   Formato: `{sistema_fuente}_{entidad_negocio}_{tipo_carga}_{fecha_carga}_{tipo_objetos}.{formato}`
*   Detalles: tipo_carga (incremental o full), fecha_carga (YYYYMMDD), tipo_objetos (t: tablas, v: vistas, q: query).

**Estructura Lakehouse Bronze:**
*   `/Bronze /CRM_Saleforce /clientes /full /2024/11/01` (`Salesforce_clientes_full_20241101.csv`)
*   `/Bronze /CRM_Saleforce /clientes /incremental /2024/11/28`

**Estructura Lakehouse Silver - Gold:**
*   `/Silver /CRM_Saleforce /clientes /CRM_Salesforce_clientes_consolidados` (tablas delta)
*   `/Gold /ventas /datamart_ventas /dim_cliente /fact_ventas`

## Nombrado de Data Warehouse
**Estructura:** `dw_capa_dominio_ambiente_datamart`
*   `dw`: Data Warehouse.
*   `capa`: `brz`, `slv`, `gld`.
*   `ambiente`: `DEV`, `QA`, `PRD`.
*   `datamart`: Nombre descriptivo (ej. Facturacion, Clientes).

## Nombrado de Eventhouse
**Estructura:** `eh_{capa}_{dominio}_{subdominio}`
*   `eh`: Eventhouse.
*   `capa`: `brz`, `slv`, `gld`.
*   Ejemplo: `eh_brz_ventas_pedidos`

## Nombrado de Eventstream
**Estructura:** `es_{proceso}_{dominio}_{subdominio}`
*   `es`: Eventstream.
*   `proceso`: `ingest`, `validate`, `transform`, `aggregate`, `publish`.
*   Ejemplo: `es_ingest_finanzas_transacciones`

## Nombrado de APIs de Microsoft Graph
**Estructura:** `mg_api_{acción}_{dominio}_{entidades}`
*   `mg_api_`: API de Graph.
*   `acción`: `sync`, `manage`, `expose`, `monitor`.
*   `entidades`: (Opcional) lista abreviada.
*   Ejemplo: `mg_api_expose_marketing_mensajes_anuncios`