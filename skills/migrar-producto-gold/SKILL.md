---
name: migrar-producto-gold
description: Valida la preparación de Bronze y Silver y migra un producto de datos (VQL Denodo / Híbrido Synapse Sabor 2 y Sabor 4) hacia la capa Gold de Microsoft Fabric generando Matriz Puente, OneLake Shortcuts, Ledgers y DDLs T-SQL propuestos con compuerta humana.
---

# Skill: Migrar Producto a Capa Gold (Validando Bronze y Silver)

Este skill implementa la **Guía Arquitectónica y Operativa de Migración a Gold** (Paridad Funcional Homóloga + Regla del 1er Salto) integrando las reglas de `VQLToFabric` con el motor determinista de `ecp-migrador-fabric-medallion`.

## Principios Obligatorios
1. **Paridad Funcional Homóloga ("Copiar el error"):** Nunca limpiar duplicados, alterar filtros ni renombrar columnas de salida respecto a la vista original de Denodo/Synapse.
2. **Regla del 1er Salto (Sabor 4 Híbrido Synapse + Denodo):** Limitar el rastreo al primer Synapse (`DMPD5.VM_*`/`V_*`) y cruzar contra `.cache/catalog_cache/fuentes_synapse.parquet`.
3. **Sin duplicación física:** Conectar Silver → Gold exclusivamente mediante **OneLake Shortcuts** (`tools/manage_shortcuts.py`).
4. **Compuerta Humana Obligatoria:** Ningún agente ejecuta `CREATE`/`ALTER`/`DROP` en Fabric Warehouse. Los scripts `ddl/*.sql` se proponen para revisión y despliegue del ingeniero.

---

## Procedimiento Paso a Paso

### 1. Validar Bronze y Silver antes de construir Gold
Ejecutar el validador pre-Gold (local y, si se tiene el GUID del workspace en Fabric, en modo solo lectura en vivo):

```bash
# Validación local (archivos .vql + fuentes_synapse.parquet + output_artefactos/)
python tools/validate_bronze_silver_for_gold.py --producto "DM_PD5" --vql-dir "gold/vqls"

# Validación en vivo contra Fabric (solo lectura, sin modificar nada)
python tools/validate_bronze_silver_for_gold.py --producto "DM_PD5" --vql-dir "gold/vqls" --workspace-id "<WORKSPACE_GUID>"
```

Interpretar el diagnóstico del escenario:
- **`ESCENARIO_A_1ER_SALTO_LISTO`**: Las vistas/tablas de 1er Salto (`VM_*`/`V_*`) ya existen en Silver → crear Shortcuts y desplegar vistas VQL traducidas.
- **`ESCENARIO_B_SOLO_TABLAS_BASE`**: Solo existen tablas base (`TH_*`/`DIM_*`) en Silver → primero reconstruir los `JOIN`s de Synapse (`VM_*`/`V_*`) en Gold sobre Shortcuts de Silver y luego montar las vistas Denodo encima.
- **`ESCENARIO_C_BRECHA_BRONZE_SILVER`**: Faltan tablas en Bronze/Silver → ejecutar `skills/migrar-subdominio-fabric` para cerrar la brecha antes del despliegue Gold.

### 2. Generar Artefactos Gold desde VQL (Matriz Puente, Shortcuts, Ledgers y DDLs)
```bash
python main.py --subdominio "DM_PD5" --capa gold --vql-dir "gold/vqls" \
  --warehouse-gold "wh_gld_dm_pd5" \
  --lakehouse-silver "lh_slv_seguridad_procesos_riesgos_hse" \
  --source-schema "dmpd5" \
  --report-schema "report_views_dm_pd5"
```

Artefactos generados en `output_artefactos/<producto>/gold/`:
- `validation_bronze_silver_<producto>.md` / `.json`: Reporte de brechas Bronze/Silver.
- `matriz_puente_<producto>.md`: Matriz Puente completa (Denodo `rv_*` ↔ `bv_*` ↔ Synapse 1er Salto ↔ Tablas Base ↔ Silver).
- `shortcuts_gold_<producto>.json`: Definición de OneLake Shortcuts Silver → Gold.
- `ledger/<vista>.md`: Trazabilidad, alertas de patrones (`patrones-base.md`) y consultas sugeridas de solo lectura.
- `ddl/<vista>.sql`: Sentencias `CREATE OR ALTER VIEW` T-SQL propuestas.
- `producto.yml`: Configuración lista para continuar auditorías detalladas con `VQLToFabric`.

### 3. Provisionar OneLake Shortcuts (si no existen)
Usar `tools/manage_shortcuts.py` en modo `--list` primero y luego crear cada shortcut faltante según `shortcuts_gold_<producto>.json`.

### 4. Compuerta Humana, Despliegue DEV y Pruebas 90/10
1. Revisar manualmente cada `ddl/*.sql` y las alertas registradas en `ledger/*.md` (en especial `P01/P02/P08/P14` si existen parámetros, `P25` por `GETDATE()`, o `P09` por semi-joins).
2. Desplegar los DDLs aprobados en el Warehouse DEV de Fabric (respetando secuencia DEV → QA → PRD).
3. Ejecutar pruebas 90/10:
   - **90% Silver:** Conteos, nulos y tipos frente a origen.
   - **10% Gold:** Conteos y agregaciones clave en Fabric Gold vs Denodo/Synapse.
4. Ejecutar `skills/documentar-workspace-purview` para asegurar descripciones completas en Purview.
