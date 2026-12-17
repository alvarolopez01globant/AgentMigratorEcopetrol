# ecp-migrador-fabric-medallion

> **Tipo de Proyecto:** **Motor Determinista de Ingeniería de Datos** + **Skills Operativos para Agente**.

Motor 100% autónomo y determinista para generar y desplegar en **Microsoft Fabric** todos los artefactos de la arquitectura Medallion (**Bronze, Silver y Gold**):
- **Capa Bronze:** YAML `SourceEntities`, Notebooks `nb_upsert_metadata` y `nb_postscript`, y `DataPipeline` JSON de ingesta.
- **Capa Silver:** Contratos YAML individuales por tabla, resolución automática de colisiones de columnas de auditoría (`fecha_creacion` -> `fecha_creacion_fuente`), `nb_ddl`, `nb_setup_yamls`, `nb_trf_data_cleaning` y `DataPipeline` de transformación.
- **Capa Gold:** OneLake Shortcuts, DDL de Fabric Warehouse y Stored Procedures.
- **Despliegue en Fabric API:** Crea jerarquía oficial de carpetas Ecopetrol (`Ingesta/`, `Preparacion/`, `Librerias/`, `Shared/`), Lakehouses, inyecta GUIDs reales de conexiones y sube configuraciones a OneLake.

---

## Instalación y Configuración

```bash
pip install -r requirements.txt
copy .env.example .env
# Para desplegar en vivo hacia Microsoft Fabric, inicie sesión con fabric-cli (fab auth login) o configure SPN en .env
```

## Uso Rápido (CLI — Modo Motor)

```bash
# 1. Listar subdominios disponibles en el catálogo local
python main.py --list-subdominios

# 2. Generar artefactos Silver (sin desplegar aún)
python main.py --subdominio "Portafolio - Planeación" --capa silver

# 3. Migrar solo tablas 'No cargadas' o una selección específica
python main.py --subdominio "Portafolio - Planeación" --solo-no-cargadas --capa all
python main.py --tablas "DIM_MONEDA,TH_RAZONES" --capa silver

# 4. Generar y desplegar directamente a un Workspace de Microsoft Fabric
python main.py --subdominio "Portafolio - Planeación" --capa all --deploy-workspace "<WORKSPACE_GUID>"
```

## Herramientas Operativas (`tools/`)

| Script | Propósito |
| :--- | :--- |
| `tools/auto_describe_workspace.py` | Escanea o inyecta descripciones normativas en Lakehouses, Notebooks, Pipelines y actividades (100% Purview / `TC-GOB-08-S`). |
| `tools/trigger_and_monitor_pipeline.py` | Dispara y monitorea en vivo cualquier pipeline Bronze o Silver en Fabric vía REST API. |
| `tools/manage_shortcuts.py` | Crea, lista o verifica Shortcuts de OneLake entre Lakehouses. |
| `tools/deploy_spark_environment.py` | Sube librerías corporativas `.whl` a un Environment de Fabric y lo enlaza a notebooks. |
| `tools/sync_bronze_queue.py` | Sincroniza archivos Parquet aterrizados en Landing Bronze con la cola de metadatos. |
| `tools/patch_fabric_notebook.py` | Inspecciona o actualiza celdas puntuales de un Notebook desplegado en Fabric. |
| `tools/verify_contracts_vs_catalog.py` | Valida pre-despliegue que los contratos YAML generados coincidan 1:1 con el catálogo. |

## Uso con Cualquier Agente IA

Lea `AGENTS.md` y los skills portables en `skills/`:
- `skills/migrar-subdominio-fabric/SKILL.md`
- `skills/documentar-workspace-purview/SKILL.md`
- `skills/operar-pipelines-fabric/SKILL.md`
