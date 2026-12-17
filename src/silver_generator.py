"""
Silver Generator:
Genera los artefactos oficiales de Microsoft Fabric para la capa Silver:
1. Contratos YAML individuales por tabla (<TABLA>.yml)
2. Notebook DDL (nb_ddl_<subdominio>.Notebook) con esquema curated y compatibility
3. Notebook Setup YAMLs (nb_setup_yamls_silver.Notebook)
4. Notebook Data Cleaning (nb_trf_data_cleaning_<subdominio>.Notebook)
5. Data Pipeline (pl_trf_<subdominio>.DataPipeline)
"""
import os
import json
import base64
from typing import Dict, Any, List
import yaml
from .catalog_resolver import TableMetadata
from .utils import COLUMNAS_AUDITORIA_SILVER


class SilverGenerator:
    def __init__(self, repo_root: str):
        self.repo_root = repo_root

    def generate(self, subdomain_info: Dict[str, Any], output_base_dir: str) -> Dict[str, str]:
        dom_slug = subdomain_info["dominio_slug"]
        sub_slug = subdomain_info["subdominio_slug"]
        prod_name = subdomain_info.get("product") or sub_slug.upper()
        prod_slug = subdomain_info.get("product_slug") or sub_slug
        tablas: List[TableMetadata] = subdomain_info["tablas"]

        silver_dir = os.path.join(output_base_dir, "silver")
        yaml_dir = os.path.join(silver_dir, f"contratos_{sub_slug}_yaml")
        os.makedirs(yaml_dir, exist_ok=True)

        lakehouse_slv_name = f"lh_slv_{sub_slug}"
        curated_schema = "dbo"
        metadata_table_name = f"{prod_slug}_config_metadata"
        has_compatibility = any(t.classification == "COMPATIBILITY" for t in tablas)

        # -------------------------------------------------------------
        # 1. GENERAR CONTRATOS YAML
        # -------------------------------------------------------------
        yaml_dict_b64 = {}
        for t in tablas:
            rename_attrs = {c.original_name: c.clean_name for c in t.columns}
            config_silver = {
                "Description": f"Configuration to transform {t.table_name} from bronze to silver layer.",
                "SilverTableName": t.clean_table_name,
                "CleansingRules": [
                    {
                        "RuleDescription": "Remove leading and trailing spaces from a string attribute.",
                        "ExprFunction": "trim(`{attribute_name}`)",
                        "CleansingAttributes": [
                            {
                                "DataType": "string",
                                "ApplyToAllColumns": True,
                                "ExcludedColumns": []
                            }
                        ]
                    }
                ],
                "DropColumns": [],
                "RenameAttributes": rename_attrs
            }

            yaml_content_str = yaml.dump(config_silver, default_flow_style=False, sort_keys=False, allow_unicode=True)
            safe_tbl_fname = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(t.table_name))
            yaml_file_name = f"{safe_tbl_fname}.yml"
            yaml_path = os.path.join(yaml_dir, yaml_file_name)
            with open(yaml_path, "w", encoding="utf-8") as yf:
                yf.write(yaml_content_str)

            yaml_dict_b64[yaml_file_name] = base64.b64encode(yaml_content_str.encode("utf-8")).decode("utf-8")

        # -------------------------------------------------------------
        # 2. GENERAR nb_ddl_<subdominio>.Notebook
        # -------------------------------------------------------------
        ddl_nb_name = f"nb_ddl_{sub_slug}"
        ddl_nb_dir = os.path.join(silver_dir, f"{ddl_nb_name}.Notebook")
        os.makedirs(ddl_nb_dir, exist_ok=True)

        cells = []
        cells.append({
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [f"%%sql\nCREATE SCHEMA IF NOT EXISTS {lakehouse_slv_name}.{curated_schema};\n"]
        })

        cells.append({
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "%%sql\n"
                f"CREATE SCHEMA IF NOT EXISTS {lakehouse_slv_name}.monitoring;\n"
                f"CREATE TABLE IF NOT EXISTS {lakehouse_slv_name}.monitoring.notebook_runs (\n"
                "    pipeline_name STRING,\n"
                "    notebook_name STRING,\n"
                "    run_id        STRING,\n"
                "    ts            TIMESTAMP,\n"
                "    level         STRING,\n"
                "    step          STRING,\n"
                "    message       STRING,\n"
                "    rows_in       BIGINT,\n"
                "    rows_out      BIGINT,\n"
                "    target        STRING\n"
                ")\n"
                "USING DELTA;\n"
            ]
        })

        if has_compatibility:
            cells.append({
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": [f"%%sql\nCREATE SCHEMA IF NOT EXISTS {lakehouse_slv_name}.compatibility;\n"]
            })

        for t in tablas:
            target_schema = "compatibility" if t.classification == "COMPATIBILITY" else curated_schema
            col_defs = []
            for c in t.columns:
                col_defs.append(f"    {c.clean_name:<32} {c.spark_type}")

            for aud_col, aud_type in COLUMNAS_AUDITORIA_SILVER:
                col_defs.append(f"    {aud_col:<32} {aud_type}")

            sql = f"%%sql\nCREATE TABLE IF NOT EXISTS {lakehouse_slv_name}.{target_schema}.{t.clean_table_name} (\n"
            sql += ",\n".join(col_defs)
            sql += "\n)\nUSING DELTA;"

            cells.append({
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": [sql + "\n"]
            })

        nb_ddl_content = {
            "cells": cells,
            "metadata": {"language_info": {"name": "python"}},
            "nbformat": 4,
            "nbformat_minor": 2
        }

        with open(os.path.join(ddl_nb_dir, "notebook-content.ipynb"), "w", encoding="utf-8") as f:
            json.dump(nb_ddl_content, f, indent=2, ensure_ascii=False)

        with open(os.path.join(ddl_nb_dir, ".platform"), "w", encoding="utf-8") as f:
            json.dump({
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
                "metadata": {"type": "Notebook", "displayName": ddl_nb_name},
                "config": {"version": "2.0", "logicalId": "00000000-0000-0000-0000-000000000000"}
            }, f, indent=2)

        # -------------------------------------------------------------
        # 3. GENERAR nb_setup_yamls_silver.Notebook
        # -------------------------------------------------------------
        setup_nb_dir = os.path.join(silver_dir, "nb_setup_yamls_silver.Notebook")
        os.makedirs(setup_nb_dir, exist_ok=True)

        setup_python_code = f"""# SCRIPT AUTO-GENERADO PARA ESCRIBIR LOS CONTRATOS YAML EN SILVER
import base64
import os

yamls = {json.dumps(yaml_dict_b64)}

dest_dir = '/lakehouse/default/Files/Ecopetrol/{prod_name}/ArchivosConfiguracion'
os.makedirs(dest_dir, exist_ok=True)

for fname, b64content in yamls.items():
    content = base64.b64decode(b64content).decode('utf-8')
    fpath = os.path.join(dest_dir, fname)
    with open(fpath, 'w', encoding='utf-8') as f:
        f.write(content)

print(f'All {{len(yamls)}} YAML contract files successfully written to Files/Ecopetrol/{prod_name}/ArchivosConfiguracion!')
"""
        nb_setup_content = {
            "cells": [{
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": [setup_python_code]
            }],
            "metadata": {"language_info": {"name": "python"}},
            "nbformat": 4,
            "nbformat_minor": 2
        }

        with open(os.path.join(setup_nb_dir, "notebook-content.ipynb"), "w", encoding="utf-8") as f:
            json.dump(nb_setup_content, f, indent=2, ensure_ascii=False)

        with open(os.path.join(setup_nb_dir, ".platform"), "w", encoding="utf-8") as f:
            json.dump({
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
                "metadata": {"type": "Notebook", "displayName": "nb_setup_yamls_silver"},
                "config": {"version": "2.0", "logicalId": "00000000-0000-0000-0000-000000000000"}
            }, f, indent=2)

        # -------------------------------------------------------------
        # 4. GENERAR nb_trf_data_cleaning_<subdominio>.Notebook
        # -------------------------------------------------------------
        clean_nb_name = f"nb_trf_data_cleaning_{sub_slug}"
        clean_nb_dir = os.path.join(silver_dir, f"{clean_nb_name}.Notebook")
        os.makedirs(clean_nb_dir, exist_ok=True)

        sample_cleaning_path = os.path.join(
            self.repo_root, "templates", "sample_fabric_items",
            "nb_trf_data_cleaning_rondas.Notebook", "notebook-content.ipynb"
        )
        if os.path.exists(sample_cleaning_path):
            with open(sample_cleaning_path, "r", encoding="utf-8") as f:
                cleaning_nb = json.load(f)
        else:
            cleaning_nb = {"cells": [], "metadata": {"language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 2}

        for cell in cleaning_nb.get("cells", []):
            src_str = "".join(cell.get("source", []))
            if "MONITORING_TABLE" in src_str:
                cell["source"] = [
                    f"NOTEBOOK_NAME = '{clean_nb_name}'\n",
                    f"MONITORING_TABLE = '{lakehouse_slv_name}.monitoring.notebook_runs'\n",
                    f"pipeline_name = 'pl_trf_{sub_slug}'\n"
                ]

        # Limpiar dependencias quemadas de otros workspaces en el template
        if "metadata" in cleaning_nb and "dependencies" in cleaning_nb["metadata"]:
            cleaning_nb["metadata"]["dependencies"] = {}

        with open(os.path.join(clean_nb_dir, "notebook-content.ipynb"), "w", encoding="utf-8") as f:
            json.dump(cleaning_nb, f, indent=2, ensure_ascii=False)

        with open(os.path.join(clean_nb_dir, ".platform"), "w", encoding="utf-8") as f:
            json.dump({
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
                "metadata": {"type": "Notebook", "displayName": clean_nb_name},
                "config": {"version": "2.0", "logicalId": "00000000-0000-0000-0000-000000000000"}
            }, f, indent=2)

        # -------------------------------------------------------------
        # 5. GENERAR pl_trf_<subdominio>.DataPipeline
        # -------------------------------------------------------------
        trf_pipe_name = f"pl_trf_{sub_slug}"
        trf_pipe_dir = os.path.join(silver_dir, f"{trf_pipe_name}.DataPipeline")
        os.makedirs(trf_pipe_dir, exist_ok=True)

        sample_trf_path = os.path.join(
            self.repo_root, "templates", "sample_fabric_items",
            "pl_trf_rondas.DataPipeline", "pipeline-content.json"
        )
        if os.path.exists(sample_trf_path):
            with open(sample_trf_path, "r", encoding="utf-8") as f:
                trf_pipeline = json.load(f)
        else:
            trf_pipeline = {"properties": {"activities": []}}

        trf_pipeline["properties"]["parameters"] = {
            "param_metadata_table_name": {
                "type": "string",
                "defaultValue": metadata_table_name
            },
            "param_metadata_schema_name": {
                "type": "string",
                "defaultValue": "dbo"
            },
            "param_silver_schema_name": {
                "type": "string",
                "defaultValue": curated_schema
            },
            "param_cleansing_config_base_path": {
                "type": "string",
                "defaultValue": f"/lakehouse/default/Files/Ecopetrol/{prod_name}/ArchivosConfiguracion/"
            }
        }

        with open(os.path.join(trf_pipe_dir, "pipeline-content.json"), "w", encoding="utf-8") as f:
            json.dump(trf_pipeline, f, indent=2, ensure_ascii=False)

        with open(os.path.join(trf_pipe_dir, ".platform"), "w", encoding="utf-8") as f:
            json.dump({
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
                "metadata": {"type": "DataPipeline", "displayName": trf_pipe_name},
                "config": {"version": "2.0", "logicalId": "00000000-0000-0000-0000-000000000000"}
            }, f, indent=2)

        return {
            "yaml_dir": yaml_dir,
            "ddl_nb_dir": ddl_nb_dir,
            "setup_nb_dir": setup_nb_dir,
            "clean_nb_dir": clean_nb_dir,
            "pipeline_dir": trf_pipe_dir
        }
