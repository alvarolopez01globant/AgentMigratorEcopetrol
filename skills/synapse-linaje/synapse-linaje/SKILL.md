---
name: synapse-linaje
description: Extrae el linaje a nivel de objeto de un esquema de Azure Synapse (SQL pool dedicado) consultando solo el catálogo (sys.*) y la configuración de ingesta aud.FileOwners. Usar cuando haya que saber qué tablas, vistas y procedimientos tiene un esquema, qué lee y qué escribe cada procedimiento, de qué tablas externas stg depende, en qué ruta del Data Lake están y qué pipeline de Data Factory las carga. Ejemplos - "haz el linaje de Talento_Humano_PR", "qué SP carga esta tabla", "quién usa la tabla NM_ACUMULADOS", "de dónde viene stg.X".
---

# Linaje de Synapse desde el catálogo

Reconstruye la cadena **objeto gold → procedimiento → tabla stg externa → ruta en el Data Lake → fila de FileOwners (pipeline de ingesta) → objeto origen** usando solo metadatos.

## Reglas de seguridad (obligatorias)

1. **Nunca leas, muestres ni copies el archivo `.env`.** Solo `scripts/synapse_query.py` lo abre y nunca imprime su contenido. No uses `cat`, `type`, `Get-Content` ni herramientas de lectura sobre él.
2. **Solo metadatos.** Consulta `sys.*`, `OBJECT_DEFINITION` y `aud.FileOwners`. No hagas `SELECT` sobre tablas de negocio (datos de empleados). Para volumen usa `05_filas_por_tabla.sql`, que lee estadísticas de particiones y no datos.
3. **Solo lectura.** El script rechaza todo lo que no sea `SELECT`/`WITH` y se conecta con `ApplicationIntent=ReadOnly`. No ejecutes procedimientos.
4. **No toques el firewall.** Si la conexión falla con "Client with IP address … is not allowed", detente y pide al usuario que gestione el acceso. No ejecutes `sp_set_firewall_rule` ni cambies reglas en Azure.
5. Si una definición SQL trae secretos (cadenas de conexión, tokens, `client_secret`), enmascáralos (`***`) en cualquier salida.

## Prerrequisitos

- Python 3 con `pyodbc` (`pip install pyodbc`) y **ODBC Driver 18 for SQL Server**.
- Un `.env` en la raíz del proyecto (o la ruta en `SYNAPSE_ENV_FILE`) con estas claves: `SYNAPSE_SERVER`, `SYNAPSE_DATABASE`, `SYNAPSE_AUTH` (`SqlPassword`, `ActiveDirectoryPassword`, `ActiveDirectoryInteractive`…), `SYNAPSE_USER` y `SYNAPSE_PASSWORD`. Si no existe, crea uno con las claves vacías y pide al usuario que lo llene. No le pidas las credenciales por el chat.
- En Windows, Python sin `-I`: con `-I` no se cargan los paquetes del usuario, como `pyodbc`.

## Flujo de trabajo

Corre los comandos desde la raíz del proyecto. `S=.agents/skills/synapse-linaje`.

**1. Ubicar el esquema** (opcional, cuando no sabes cómo se llama o qué hay):
```bash
python $S/scripts/synapse_query.py -f $S/sql/01_inventario_esquemas.sql -p esquemas=Talento_Humano,Talento_Humano_PR,stg
python $S/scripts/synapse_query.py -f $S/sql/08_buscar_objetos.sql -p "patron=%PLAN[_]R%"
```

**2. Extracción completa** (un comando):
```bash
python $S/scripts/extraer_linaje.py --esquema Talento_Humano_PR --out synapse_meta/pr \
       --fileowners Talento_Humano,Talento_Humano_AUTF,Talento_Humano_Historia,Talento_Humano_Maestras,Talento_Humano_PerPerson
```
- Repite `--esquema` para trazar varios esquemas.
- `--stg` cambia el esquema de las tablas externas (por defecto `stg`).
- `--columnas` exporta también la estructura de columnas.
- `--desde <carpeta>` reprocesa una extracción anterior sin conectarse.

Archivos que genera:

| Archivo | Contenido |
|---|---|
| `objetos.csv`, `inventario.csv` | Tablas, vistas, SPs y funciones con fechas de creación y modificación |
| `definiciones.csv` | SQL de cada vista, SP y función |
| `dependencias.csv` | Por módulo: `escribe`, `lee`, `lee_y_escribe_misma_tabla`, `ejecuta`, `funciones` |
| `aristas.csv` | Grafo `origen → destino` con el módulo que lo hace; se recorre para armar cadenas |
| `tablas_externas.csv` | Tablas stg con `location` en el lago y data source |
| `stg_a_origen.csv` | Tabla stg usada → ruta → fila de FileOwners (SubProcess, Source, objeto origen, activa) |
| `filas.csv` | Filas por tabla, tomadas de las estadísticas |

**3. Búsquedas puntuales:**
```bash
# ¿Quién invoca o menciona un objeto? (escapa "_" como [_])
python $S/scripts/synapse_query.py -f $S/sql/07_quien_usa.sql -p "patron=usp[_]Calculo[_]Th[_]Funcionarios[_]Retiro"
# Definición de un objeto de otro esquema (p. ej. el SP que lee el Lookup del ADF)
python $S/scripts/synapse_query.py -f $S/sql/11_definicion_objeto.sql -p objeto=aud.talentohumano_uspReadFileOwners
# Configuración de ingesta
python $S/scripts/synapse_query.py -f $S/sql/09_fileowners_resumen.sql
```

**4. Interpretar y cerrar el linaje.** Lee [references/contexto_talento_humano.md](references/contexto_talento_humano.md), que explica cómo pasar de `SubProcess` o de una ruta del lago al pipeline de Data Factory. Aplica estas reglas:
- Una tabla con escritor en `dependencias.csv` se carga con un SP. Para saber quién lo ejecuta, busca el nombre del SP en los pipelines exportados de Data Factory (actividades `SqlServerStoredProcedure`). Si ningún pipeline ni módulo (`07_quien_usa.sql`) lo invoca, márcalo como **externo / sin orquestador**.
- Una tabla sin escritor de SQL probablemente se carga con un Data Flow o una actividad Copy del ADF. Búscala en los datasets `AzureSqlDWTable`.
- Una stg con `stg_a_origen.observacion = "sin fila en FileOwners"` la carga otro proceso. Busca su carpeta (`location`) en los datasets de sink de los pipelines. Ejemplo: `SHAREPOINT/<carpeta>` corresponde a una Copy desde SharePoint, y `TALENTO_HUMANO_AUTF/...` al factory AUTF.
- `lee_y_escribe_misma_tabla` suele ser un `INSERT … WHERE NOT EXISTS` o un `UPDATE` sobre la propia tabla. **No es un ciclo de linaje.** Un ciclo real aparece cuando A escribe B, B escribe C y C lee A.

**5. Entregar.** Resume para el usuario el número de objetos por tipo, los SPs orquestados y los externos, las fuentes por sistema, las stg sin proceso de carga y los hallazgos. Indica siempre de qué ambiente salió la metadata (DEV o PRD).

## Límites conocidos

- El parser es por expresiones regulares: cubre `INSERT/UPDATE/DELETE/TRUNCATE/MERGE/CREATE TABLE/RENAME OBJECT` y `FROM/JOIN/APPLY`. Omite SQL dinámico (`EXEC(@sql)`) y nombres sin esquema que no puede resolver (alias, CTE). Si un módulo queda con `lee` vacío, revisa su definición a mano.
- El linaje es por objeto, no por columna.
- `05_filas_por_tabla.sql` requiere `VIEW DATABASE STATE`. Si falla, el extractor sigue sin ese archivo.
- En un ambiente, `aud.FileOwners` refleja la configuración que cargó el ADF de ese ambiente. DEV y PRD pueden diferir, por ejemplo en `IndRecordActive`. Confirma el estado de PRD con la salida del Lookup de una ejecución de PRD.
