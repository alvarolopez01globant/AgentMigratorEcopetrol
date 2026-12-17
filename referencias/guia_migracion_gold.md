# Guía Arquitectónica y Operativa de Referencia: Migración a la Capa Gold (Microsoft Fabric)

> Documento maestro de referencia permanente para `ecp-migrador-fabric-medallion` (basado en los lineamientos técnicos de Nelson Manuel Moreno Restrepo y el equipo SWAT).

---

## 1. Principio Rector: Paridad Funcional Homóloga ("Arqueología Forense")

1. **Principio de Replicación Exacta ("Copiar el error"):**
   - La capa Gold en Fabric debe replicar **con exactitud de espejo** las estructuras, contratos, columnas y resultados de los datos existentes (Denodo, Synapse y Data Factories).
   - **Prohibido** limpiar duplicados, corregir filtros de negocio o "optimizar" consultas durante la migración si eso altera las cifras respecto al sistema legado.
   - En **Silver** se mantiene la tabla única (sin duplicar la misma tabla física 10 veces). En **Gold** se replica exactamente la salida que espera el consumidor/Power BI/API, incluso si repite tablas en distintos esquemas o conserva filas duplicadas de origen.

---

## 2. Clasificación Completa por "Sabores" de Producto

| Sabor | Origen Principal | Alcance en Capas | Estrategia Técnica en Fabric |
|---|---|---|---|
| **Sabor 1: SAP Transaccional** | SAP DB / S/4HANA | **Silver** (Gold solo por excepción) | Ingesta completa sin filtros a Silver con campos de auditoría (`fecha_creacion`, `fecha_actualizacion`, `nombre_proceso`). Si Silver es idéntica al origen, se omite Gold. |
| **Sabor 2: Vistas Denodo (DQL/VQL)** | Denodo (`rv_*` / `bv_*`) | **Gold** | Traducción 1:1 de VQL a T-SQL en Fabric Warehouse (`VQLToFabric`). Los parámetros obligatorios (`USING PARAMETERS`) se resuelven sin `CAST(NULL AS ...)` (patrones P01, P02, P08, P14). |
| **Sabor 3: Synapse & Data Factory** | Synapse / ADF | **Gold** | **Regla del 1er Salto**: limitar el rastreo al primer Synapse. Extraer DDL de Synapse y JSON de ADF para reconstruir en **PySpark Notebooks** o Pipelines nativos. **Prohibido copiar Dataflow Legacy (Gen1)**. |
| **Sabor 4: Híbrido Synapse + Denodo** | Synapse + Denodo | **Gold** | 1) Mapear punto de encuentro Denodo ↔ Synapse.<br>2) Construir **Matriz Puente** (Origen Synapse ↔ Silver ↔ Shortcut ↔ Gold).<br>3) Si Silver tiene el 1er Salto (`VM_*`/`V_*`), conectar vía OneLake Shortcuts; si Silver solo tiene tablas base, reconstruir primero la vista de Synapse en Gold.<br>4) Montar encima las vistas Denodo traducidas a T-SQL. |
| **Sabor 5: Excel / SharePoint** | SharePoint / Logic Apps / ADLS | **Gold** | Logic Apps → ADLS (Bronze) → Delta en Silver → **OneLake Shortcuts** hacia Gold. Tablas manuales (`INSERT INTO`) se integran como fuentes fijas en Excel. |
| **Sabor 6: Auditables vs. Deprecados** | Históricos SQL / Synapse | **Gold Completo** (Auditables) | Productos auditables (ej. Plan Retiro) se migran al **100% histórico** (cumplimiento 5–9 años). Esquemas deprecados se descartan antes de migrar. |

---

## 3. Reglas Técnicas y de Gobernanza Obligatorias

1. **OneLake Shortcuts (Cero Duplicación Física):** Gold consume Silver mediante Shortcuts de OneLake (`tools/manage_shortcuts.py`), usando referencias de 3 partes `[lakehouse].[esquema].[tabla]` en T-SQL.
2. **Prohibición de Dataflows Legacy:** Todo Dataflow antiguo se reemplaza por **PySpark Notebooks** o **Data Pipelines** nativos de Fabric.
3. **Nomenclatura de Workspaces:**
   - **Silver:** nombre del subdominio (ej. `gestion_entorno`).
   - **Gold:** nombre del producto (ej. `Prometeo`, `PermisosDeTrabajoJ5Gold`), **sin el sufijo `-GLB`** en solicitudes oficiales QA/PRD.
4. **Flujo CI/CD y Compuerta Humana:**
   - Secuencia estricta **DEV → QA → PRD** (prohibidos ajustes manuales en QA/PRD).
   - Ningún agente ejecuta `CREATE`/`ALTER`/`DROP` en Fabric Warehouse: propone el DDL (`ddl/*.sql`) y el ledger (`ledger/*.md`) para revisión humana.
   - Completar descripciones en Purview (`tools/auto_describe_workspace.py`) y el *Deployment Readiness Checklist*.

---

## 4. Proceso Paso a Paso en `ecp-migrador-fabric-medallion`

1. **Validación Pre-Gold (Bronze & Silver):**
   ```bash
   python tools/validate_bronze_silver_for_gold.py --producto "<PRODUCTO>" --vql-dir "<DIR_VQL>" --workspace-id "<WORKSPACE_GUID>"
   ```
   - `ESCENARIO_A_1ER_SALTO_LISTO`: `VM_*`/`V_*` ya existen en Silver → Shortcuts + `VQLToFabric`.
   - `ESCENARIO_B_SOLO_TABLAS_BASE`: Solo existen tablas base en Silver → reconstruir `JOIN`s de Synapse/ADF en Gold (requiere JSON de ADF y/o DDL de Synapse) + `VQLToFabric`.
   - `ESCENARIO_C_BRECHA_BRONZE_SILVER`: Faltan tablas → completar Bronze/Silver con `skills/migrar-subdominio-fabric`.
2. **Generación de Artefactos Gold (Matriz Puente, Shortcuts, Ledgers y DDLs):**
   ```bash
   python main.py --subdominio "<PRODUCTO>" --capa gold --vql-dir "<DIR_VQL>" \
     --warehouse-gold "<WH_GOLD>" --lakehouse-silver "<LH_SILVER>" \
     --source-schema "<ESQUEMA_SILVER>" --report-schema "<ESQUEMA_GOLD>"
   ```
3. **Pruebas Modelo 90/10:**
   - **90% Silver:** Conteos, nulos y tipos frente al origen.
   - **10% Gold:** Conteos y agregaciones clave de las vistas finales en Fabric Gold frente a Denodo (ODBC) / Synapse, verificando paridad exacta.
