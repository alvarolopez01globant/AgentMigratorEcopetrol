"""
Gold Generator:
Genera los artefactos oficiales de Microsoft Fabric para la capa Gold:
- Definición de OneLake Shortcuts (shortcuts_gold_<subdominio>.json) para acceso directo a Silver sin duplicar datos.
- DDLs T-SQL para Fabric Data Warehouse (ddl_warehouse_gold_<subdominio>.sql) con tablas físicas
  de Dimensiones (dim_*) y Hechos (th_*), llaves sustitutas sk_* y auditoría corporativa.
- Stored Procedures T-SQL de carga dimensional (procedures_warehouse_gold_<subdominio>.sql).
"""
import os
import json
from typing import Dict, Any, List
from .catalog_resolver import TableMetadata
from .utils import COLUMNAS_AUDITORIA_GOLD


class GoldGenerator:
    def __init__(self, repo_root: str):
        self.repo_root = repo_root

    def _classify_dim_or_fact(self, table_name: str) -> str:
        """
        Determina si una entidad debe modelarse como Dimensión (dim_) o Hecho (th_)
        según las convenciones de Ecopetrol.
        """
        t = table_name.lower()
        if any(w in t for w in ["trans", "mov", "hecho", "fact", "factura", "venta", "costo", "ejecucion", "hist", "log"]):
            return "th"
        return "dim"

    def generate(self, subdomain_info: Dict[str, Any], output_base_dir: str) -> Dict[str, str]:
        sub_slug = subdomain_info["subdominio_slug"]
        dom_slug = subdomain_info["dominio_slug"]
        tablas: List[TableMetadata] = subdomain_info["tablas"]

        gold_dir = os.path.join(output_base_dir, "gold")
        os.makedirs(gold_dir, exist_ok=True)

        dw_name = f"dw_gld_{dom_slug}_{sub_slug}"
        lakehouse_slv_name = f"lh_slv_{dom_slug}"
        curated_schema = f"{dom_slug}_{sub_slug}"

        # -------------------------------------------------------------
        # 1. GENERAR DEFINICIÓN DE ONELAKE SHORTCUTS
        # -------------------------------------------------------------
        shortcuts = []
        for t in tablas:
            target_schema = "compatibility" if t.classification == "COMPATIBILITY" else curated_schema
            shortcuts.append({
                "shortcutName": t.clean_table_name,
                "targetPath": f"OneLake/{lakehouse_slv_name}/Tables/{target_schema}/{t.clean_table_name}",
                "classification": t.classification,
                "description": f"Shortcut OneLake a tabla Delta Silver {t.clean_table_name} ({t.classification})"
            })

        shortcuts_file = os.path.join(gold_dir, f"shortcuts_gold_{sub_slug}.json")
        with open(shortcuts_file, "w", encoding="utf-8") as f:
            json.dump({
                "warehouse": dw_name,
                "shortcuts": shortcuts
            }, f, indent=2, ensure_ascii=False)

        # -------------------------------------------------------------
        # 2. GENERAR DDL T-SQL PARA FABRIC WAREHOUSE (dim_* y th_*)
        # -------------------------------------------------------------
        ddl_sql_lines = [
            f"-- ==============================================================================",
            f"-- DDL Fabric Data Warehouse: {dw_name}",
            f"-- Subdominio: {subdomain_info['subdominio']}",
            f"-- Convención Ecopetrol: Dimensiones (dim_*), Hechos (th_*), Llaves sk_* y Auditoría",
            f"-- ==============================================================================\n",
            f"CREATE SCHEMA IF NOT EXISTS {curated_schema};\nGO\n"
        ]

        procedures_sql_lines = [
            f"-- ==============================================================================",
            f"-- Procedimientos Almacenados T-SQL para Carga Dimensional: {dw_name}",
            f"-- Consumen los OneLake Shortcuts de Silver y cargan las tablas físicas de Gold",
            f"-- ==============================================================================\n"
        ]

        for t in tablas:
            kind = self._classify_dim_or_fact(t.clean_table_name)
            physical_table_name = f"{kind}_{t.clean_table_name}"
            sk_col_name = f"sk_{t.clean_table_name}"
            
            # Construcción DDL
            col_definitions = [f"    {sk_col_name:<32} BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY"]
            
            insert_cols = []
            select_cols = []

            for c in t.columns:
                col_definitions.append(f"    {c.clean_name:<32} {c.tsql_type}")
                insert_cols.append(c.clean_name)
                select_cols.append(f"s.{c.clean_name}")

            # Auditoría
            for aud_col, aud_type in COLUMNAS_AUDITORIA_GOLD:
                col_definitions.append(f"    {aud_col:<32} {aud_type}")

            ddl_table = f"CREATE TABLE {curated_schema}.{physical_table_name} (\n"
            ddl_table += ",\n".join(col_definitions)
            ddl_table += "\n);\nGO\n"
            ddl_sql_lines.append(ddl_table)

            # Construcción Stored Procedure de Carga
            proc_name = f"sp_load_{physical_table_name}"
            insert_cols_str = ",\n        ".join(insert_cols + ["fecha_creacion", "fecha_actualizacion", "nombre_proceso"])
            select_cols_str = ",\n        ".join(select_cols + ["SYSDATETIME()", "SYSDATETIME()", f"'{proc_name}'"])

            proc_sql = f"""CREATE OR ALTER PROCEDURE {curated_schema}.{proc_name}
AS
BEGIN
    SET NOCOUNT ON;

    -- Carga física desde el Shortcut de Silver
    INSERT INTO {curated_schema}.{physical_table_name} (
        {insert_cols_str}
    )
    SELECT
        {select_cols_str}
    FROM shortcut_silver.{t.clean_table_name} s;
END;
GO
"""
            procedures_sql_lines.append(proc_sql)

        ddl_sql_file = os.path.join(gold_dir, f"ddl_warehouse_gold_{sub_slug}.sql")
        with open(ddl_sql_file, "w", encoding="utf-8") as f:
            f.write("\n".join(ddl_sql_lines))

        proc_sql_file = os.path.join(gold_dir, f"procedures_warehouse_gold_{sub_slug}.sql")
        with open(proc_sql_file, "w", encoding="utf-8") as f:
            f.write("\n".join(procedures_sql_lines))

        return {
            "shortcuts_file": shortcuts_file,
            "ddl_sql_file": ddl_sql_file,
            "proc_sql_file": proc_sql_file
        }

    def generate_from_vql(
        self,
        product: str,
        vql_dir: str,
        output_base_dir: str,
        warehouse_gold: str = "",
        lakehouse_silver: str = "",
        source_schema: str = "dbo",
        report_schema: str = "",
        subdomain_slug: str | None = None,
        workspace_id: str | None = None,
    ) -> Dict[str, Any]:
        """
        Genera los artefactos Gold completos a partir de archivos VQL locales (Sabor 2 y Sabor 4):
        - Validación pre-Gold de Bronze y Silver (local y opcionalmente en vivo en Fabric)
        - Matriz Puente (Bridge Matrix) con linaje de 1er Salto Synapse
        - Definición de OneLake Shortcuts (shortcuts_gold_<slug>.json)
        - Vistas T-SQL propuestas (ddl/*.sql) y ledgers (ledger/*.md) compatibles con VQLToFabric
        - Configuración producto.yml para integración directa con el harness VQLToFabric
        """
        from pathlib import Path
        from .utils import to_snake
        from .vql_translator import (
            generate_bridge_matrix_markdown,
            generate_ledger_markdown,
            load_synapse_lineage_for_product,
            parse_vql_directory,
            translate_report_view_to_tsql,
        )
        from tools.validate_bronze_silver_for_gold import (
            evaluate_readiness,
            render_validation_markdown,
            scan_live_fabric_workspace,
            scan_local_bronze_silver,
        )

        prod_slug = to_snake(product)
        dw_name = warehouse_gold or f"wh_gld_{prod_slug}"
        lh_slv_name = lakehouse_silver or f"lh_slv_{prod_slug}"
        rep_schema = report_schema or f"report_views_{prod_slug}"

        gold_dir = Path(output_base_dir) / "gold"
        ddl_dir = gold_dir / "ddl"
        ledger_dir = gold_dir / "ledger"
        ddl_dir.mkdir(parents=True, exist_ok=True)
        ledger_dir.mkdir(parents=True, exist_ok=True)

        # 1. Parsear VQLs + linaje 1er salto Synapse
        analysis = parse_vql_directory(vql_dir, product=product)
        syn_lineage = load_synapse_lineage_for_product(self.repo_root, product)

        # 2. Validación Bronze & Silver (local + opcional en vivo Fabric solo lectura)
        local_scan = scan_local_bronze_silver(Path(self.repo_root), subdomain_slug=subdomain_slug)
        live_scan = scan_live_fabric_workspace(workspace_id) if workspace_id else None
        val_report = evaluate_readiness(analysis, syn_lineage, local_scan, live_scan)

        val_md_file = gold_dir / f"validation_bronze_silver_{prod_slug}.md"
        val_json_file = gold_dir / f"validation_bronze_silver_{prod_slug}.json"
        val_md_file.write_text(render_validation_markdown(val_report), encoding="utf-8")
        val_json_file.write_text(json.dumps(val_report, indent=2, ensure_ascii=False), encoding="utf-8")

        # 3. Matriz Puente (Bridge Matrix)
        bridge_md = generate_bridge_matrix_markdown(
            analysis=analysis,
            synapse_lineage=syn_lineage,
            silver_status_map=val_report["silver_status_map"],
            source_lakehouse=lh_slv_name,
            source_schema=source_schema,
            report_schema=rep_schema,
        )
        bridge_file = gold_dir / f"matriz_puente_{prod_slug}.md"
        bridge_file.write_text(bridge_md, encoding="utf-8")

        # 4. Definición de OneLake Shortcuts (sin duplicar datos desde Silver)
        shortcuts = []
        for bv in sorted(analysis.base_views.values(), key=lambda x: x.name):
            rel_name = (bv.relation_name or bv.name).lower()
            shortcuts.append({
                "shortcutName": rel_name,
                "targetPath": f"OneLake/{lh_slv_name}/Tables/{source_schema}/{rel_name}",
                "synapseOrigin": f"{bv.schema_name}.{bv.relation_name}" if bv.schema_name else bv.relation_name,
                "baseViewDenodo": bv.name,
                "description": f"Shortcut OneLake a tabla Silver {rel_name} (origen {bv.datasource_name})",
            })
        shortcuts_file = gold_dir / f"shortcuts_gold_{prod_slug}.json"
        shortcuts_file.write_text(
            json.dumps({
                "product": product,
                "sabor": analysis.sabor,
                "warehouse": dw_name,
                "sourceLakehouse": lh_slv_name,
                "shortcuts": shortcuts,
            }, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        # 5. Traducción VQL -> T-SQL (ddl/*.sql + ledger/*.md)
        ddl_files: List[str] = []
        ledger_files: List[str] = []
        all_alerts: Dict[str, List[str]] = {}

        for rv in sorted(analysis.report_views.values(), key=lambda x: x.name):
            ddl_sql, alerts = translate_report_view_to_tsql(
                rv=rv,
                analysis=analysis,
                report_schema=rep_schema,
                source_lakehouse=lh_slv_name,
                source_schema=source_schema,
            )
            ddl_path = ddl_dir / f"{rv.name}.sql"
            ddl_path.write_text(ddl_sql, encoding="utf-8")
            ddl_files.append(str(ddl_path))

            rel_key = ""
            if rv.base_views_referenced:
                bv_obj = analysis.base_views.get(rv.base_views_referenced[0].lower())
                if bv_obj:
                    rel_key = bv_obj.relation_name.lower()

            ledger_md = generate_ledger_markdown(
                rv=rv,
                analysis=analysis,
                ddl_sql=ddl_sql,
                alerts=alerts,
                report_schema=rep_schema,
                synapse_lineage=syn_lineage.get(rel_key, []),
            )
            ledger_path = ledger_dir / f"{rv.name}.md"
            ledger_path.write_text(ledger_md, encoding="utf-8")
            ledger_files.append(str(ledger_path))

            if alerts:
                all_alerts[rv.name] = alerts

        # 6. Archivo producto.yml compatible con VQLToFabric
        producto_yml = f"""# Configuración generada automáticamente para VQLToFabric
producto:
  nombre: {product}
  descripcion: Producto {product} ({analysis.sabor})

vql:
  directorio: {vql_dir}
  prefijos:
    report_view: rv_
    base_view: bv_
  origen_fisico:
    - 'ds_synapse'

fabric:
  workspace: {workspace_id or f'WS-FB-DEV-{product}'}
  warehouse: {dw_name}
  lakehouse_gold: {lh_slv_name}
  esquemas:
    report: {rep_schema}
    projection: ""
  fuentes_lakehouse:
    - {source_schema}

despliegue:
  metodo: "Revisión humana obligatoria -> despliegue manual en Fabric Warehouse DEV"
  convencion_archivo: "ddl/{{vista}}.sql"
"""
        producto_yml_file = gold_dir / "producto.yml"
        producto_yml_file.write_text(producto_yml, encoding="utf-8")

        return {
            "gold_dir": str(gold_dir),
            "validation_md": str(val_md_file),
            "validation_json": str(val_json_file),
            "scenario": val_report["scenario"],
            "bridge_matrix_file": str(bridge_file),
            "shortcuts_file": str(shortcuts_file),
            "producto_yml": str(producto_yml_file),
            "ddl_files": ddl_files,
            "ledger_files": ledger_files,
            "alerts_by_view": all_alerts,
            "sabor": analysis.sabor,
        }
