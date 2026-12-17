"""
Bronze Generator:
Genera los artefactos oficiales de Microsoft Fabric para la capa Bronze siguiendo el
estándar corporativo de Ecopetrol (Democratización de Datos):
1. <producto>_config_metadata.yml (SourceEntities con Id, SourceDatabase, SourceSelectQuery,
   SinkDirectory, SinkFileName, DataLoadingBehavior, CopyEnabled)
2. nb_otr_upsert_metadata_<subdominio>.Notebook (sincroniza el YAML con la tabla Delta de control)
3. nb_otr_update_metadata_postscript_<subdominio>.Notebook (actualiza watermark y cola UnprocessedFilesSilver)
4. pl_data_<subdominio>.DataPipeline (orquestador de ingesta con NB_Upsert_Metadata -> LK_Get_Metadata_Values
   -> FL_Active_Sources (@equals(item().CopyEnabled, true)) -> FE_Source_Ingest_Bronze)
"""
import os
import json
import yaml
from typing import Dict, Any, List
from .catalog_resolver import TableMetadata


class BronzeGenerator:
    def __init__(self, repo_root: str):
        self.repo_root = repo_root

    def generate(self, subdomain_info: Dict[str, Any], output_base_dir: str) -> Dict[str, str]:
        sub_slug = subdomain_info["subdominio_slug"]
        prod_name = subdomain_info.get("product") or sub_slug.upper()
        prod_slug = subdomain_info.get("product_slug") or sub_slug
        tablas: List[TableMetadata] = subdomain_info["tablas"]

        bronze_dir = os.path.join(output_base_dir, "bronze")
        os.makedirs(bronze_dir, exist_ok=True)

        lakehouse_brz_name = f"lh_brz_{sub_slug}"
        lakehouse_slv_name = f"lh_slv_{sub_slug}"
        metadata_table_name = f"{prod_slug}_config_metadata"
        config_yml_filename = f"{prod_slug}_config_metadata.yml"
        config_fabric_path = f"/lakehouse/default/Files/Ecopetrol/{prod_name}/ArchivosConfiguracion/{config_yml_filename}"

        # ---------------------------------------------------------------------
        # 1. Generar <producto>_config_metadata.yml (SourceEntities) y tables_config_bronze.json
        # ---------------------------------------------------------------------
        source_entities = []
        tables_config_json = []

        for idx, t in enumerate(tablas, start=1):
            col_names = [f'"{c.original_name}"' for c in t.columns]
            cols_sql = ", ".join(col_names) if col_names else "*"
            select_query = f'SELECT {cols_sql} FROM "{t.source_schema}"."{t.table_name}"'
            sink_dir = t.landing_path or f"Ecopetrol/{prod_name}/Tablas/{t.table_name}"
            conn_db = t.connection_name or subdomain_info.get("connection_name") or "cnx_default"

            # Detectar posible llave primaria (GK_*, PK_*, ID_*)
            pk_candidates = [
                c.original_name for c in t.columns
                if c.original_name.upper().startswith(("GK_", "PK_", "ID_"))
            ]
            pk_val = pk_candidates[0] if pk_candidates else "NA"

            entity_entry = {
                "Id": idx,
                "SourceDatabase": conn_db,
                "SourceSelectQuery": select_query,
                "SourcePrimaryKey": pk_val,
                "SinkDirectory": sink_dir,
                "SinkFileName": t.table_name,
                "DataLoadingBehavior": t.load_type,
                "WatermarkColumnName": None,
                "WatermarkColumnStartValue": None,
                "Properties": {
                    "CopyEnabled": bool(t.copy_enabled),
                    "UpdateWatermarkColumnStartValue": False
                }
            }
            source_entities.append(entity_entry)

            tables_config_json.append({
                "Id": idx,
                "tableName": t.table_name,
                "schemaName": t.source_schema,
                "sourceSystem": t.source_system,
                "sourceConnection": conn_db,
                "destinationPath": f"Files/{sink_dir}",
                "loadType": t.load_type,
                "copyEnabled": bool(t.copy_enabled)
            })

        config_yml_path = os.path.join(bronze_dir, config_yml_filename)
        with open(config_yml_path, "w", encoding="utf-8") as yf:
            yaml.dump({"SourceEntities": source_entities}, yf, default_flow_style=False, sort_keys=False, allow_unicode=True)

        config_json_path = os.path.join(bronze_dir, "tables_config_bronze.json")
        with open(config_json_path, "w", encoding="utf-8") as jf:
            json.dump(tables_config_json, jf, indent=2, ensure_ascii=False)

        # ---------------------------------------------------------------------
        # 2. Generar nb_otr_upsert_metadata_<sub_slug>.Notebook
        # ---------------------------------------------------------------------
        upsert_nb_name = f"nb_otr_upsert_metadata_{sub_slug}"
        upsert_nb_dir = os.path.join(bronze_dir, f"{upsert_nb_name}.Notebook")
        os.makedirs(upsert_nb_dir, exist_ok=True)

        upsert_cells = [
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {"microsoft": {"language": "python", "language_group": "synapse_pyspark"}},
                "outputs": [],
                "source": [
                    f"# PROYECTO : DEMOCRATIZACION DE DATOS\n",
                    f"# NOMBRE   : {upsert_nb_name}\n",
                    f"# OBJETIVO : Sincroniza {config_yml_filename} con la tabla Delta {metadata_table_name} en Bronze.\n",
                    "from pyspark.sql import SparkSession\n",
                    "from pyspark.sql.functions import col, lit, current_timestamp, from_utc_timestamp\n",
                    "from pyspark.sql.types import StructType, StructField, IntegerType, StringType, BooleanType, MapType\n",
                    "from delta.tables import DeltaTable\n",
                    "import yaml\n",
                    "\n",
                    "spark = SparkSession.builder.getOrCreate()\n"
                ]
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {"microsoft": {"language": "python", "language_group": "synapse_pyspark"}, "tags": ["parameters"]},
                "outputs": [],
                "source": [
                    f"config_file_path = '{config_fabric_path}'\n",
                    f"metadata_table_name = '{metadata_table_name}'\n"
                ]
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {"microsoft": {"language": "python", "language_group": "synapse_pyspark"}},
                "outputs": [],
                "source": [
                    "spark.sql(f\"\"\"\n",
                    "CREATE TABLE IF NOT EXISTS {metadata_table_name} (\n",
                    "    Id INT NOT NULL,\n",
                    "    SourceDatabase STRING,\n",
                    "    SourceSelectQuery STRING,\n",
                    "    SourcePrimaryKey STRING,\n",
                    "    SinkDirectory STRING,\n",
                    "    SinkFileName STRING,\n",
                    "    DataLoadingBehavior STRING,\n",
                    "    WatermarkColumnName STRING,\n",
                    "    WatermarkColumnStartValue TIMESTAMP,\n",
                    "    UnprocessedFilesSilver STRING,\n",
                    "    CopyEnabled BOOLEAN,\n",
                    "    InsertDate TIMESTAMP,\n",
                    "    UpdateDate TIMESTAMP\n",
                    ") USING DELTA PARTITIONED BY (Id)\n",
                    "\"\"\")\n",
                    "\n",
                    "with open(config_file_path, 'r', encoding='utf-8') as f:\n",
                    "    yml_data = yaml.safe_load(f)\n",
                    "\n",
                    "entities = yml_data.get('SourceEntities', [])\n",
                    "schema_se = StructType([\n",
                    "    StructField('Id', IntegerType(), False),\n",
                    "    StructField('SourceDatabase', StringType(), True),\n",
                    "    StructField('SourceSelectQuery', StringType(), True),\n",
                    "    StructField('SourcePrimaryKey', StringType(), True),\n",
                    "    StructField('SinkDirectory', StringType(), True),\n",
                    "    StructField('SinkFileName', StringType(), True),\n",
                    "    StructField('DataLoadingBehavior', StringType(), True),\n",
                    "    StructField('WatermarkColumnName', StringType(), True),\n",
                    "    StructField('WatermarkColumnStartValue', StringType(), True),\n",
                    "    StructField('Properties', MapType(StringType(), BooleanType()), True)\n",
                    "])\n",
                    "\n",
                    "df_raw = spark.createDataFrame(entities, schema_se)\n",
                    "df_trf = (\n",
                    "    df_raw.withColumn('CopyEnabled', col('Properties')['CopyEnabled'])\n",
                    "    .withColumn('InsertDate', from_utc_timestamp(current_timestamp(), 'America/Bogota'))\n",
                    "    .withColumn('UpdateDate', from_utc_timestamp(current_timestamp(), 'America/Bogota'))\n",
                    "    .withColumn('UnprocessedFilesSilver', lit(None).cast(StringType()))\n",
                    "    .drop('Properties')\n",
                    ")\n",
                    "\n",
                    "dt = DeltaTable.forName(spark, metadata_table_name)\n",
                    "dt.alias('t').merge(df_trf.alias('s'), 't.Id = s.Id').whenMatchedUpdate(set={\n",
                    "    'SourceDatabase': 's.SourceDatabase',\n",
                    "    'SourceSelectQuery': 's.SourceSelectQuery',\n",
                    "    'SourcePrimaryKey': 's.SourcePrimaryKey',\n",
                    "    'SinkDirectory': 's.SinkDirectory',\n",
                    "    'SinkFileName': 's.SinkFileName',\n",
                    "    'DataLoadingBehavior': 's.DataLoadingBehavior',\n",
                    "    'CopyEnabled': 's.CopyEnabled',\n",
                    "    'UpdateDate': 's.UpdateDate'\n",
                    "}).whenNotMatchedInsertAll().execute()\n",
                    "print(f'Upsert exitoso en {metadata_table_name}: {len(entities)} entidades registradas.')\n"
                ]
            }
        ]
        self._write_notebook(upsert_nb_dir, upsert_nb_name, upsert_cells)

        # ---------------------------------------------------------------------
        # 3. Generar nb_otr_update_metadata_postscript_<sub_slug>.Notebook
        # ---------------------------------------------------------------------
        post_nb_name = f"nb_otr_update_metadata_postscript_{sub_slug}"
        post_nb_dir = os.path.join(bronze_dir, f"{post_nb_name}.Notebook")
        os.makedirs(post_nb_dir, exist_ok=True)

        post_cells = [
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {"microsoft": {"language": "python", "language_group": "synapse_pyspark"}, "tags": ["parameters"]},
                "outputs": [],
                "source": [
                    "source_id = 1\n",
                    "sink_directory = ''\n",
                    "sink_file_name = ''\n",
                    "watermark_column_name = ''\n",
                    f"metadata_table_name = '{metadata_table_name}'\n",
                    "data_loading_behavior = 'FullLoad'\n"
                ]
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {"microsoft": {"language": "python", "language_group": "synapse_pyspark"}},
                "outputs": [],
                "source": [
                    "from pyspark.sql import SparkSession\n",
                    "from pyspark.sql.functions import col, when, concat_ws, lit, current_timestamp, from_utc_timestamp\n",
                    "from delta.tables import DeltaTable\n",
                    "\n",
                    "spark = SparkSession.builder.getOrCreate()\n",
                    "source_path = f'Files/{sink_directory}/{sink_file_name}'\n",
                    "dt = DeltaTable.forName(spark, metadata_table_name)\n",
                    "dt.update(\n",
                    "    condition=f'Id = {int(source_id)}',\n",
                    "    set={\n",
                    "        'UnprocessedFilesSilver': when(\n",
                    "            col('UnprocessedFilesSilver').isNull() | (col('UnprocessedFilesSilver') == ''),\n",
                    "            lit(source_path)\n",
                    "        ).otherwise(concat_ws(',', col('UnprocessedFilesSilver'), lit(source_path))),\n",
                    "        'UpdateDate': from_utc_timestamp(current_timestamp(), 'America/Bogota')\n",
                    "    }\n",
                    ")\n",
                    "print(f'Postscript actualizado para Id={source_id} -> {source_path}')\n"
                ]
            }
        ]
        self._write_notebook(post_nb_dir, post_nb_name, post_cells)

        # ---------------------------------------------------------------------
        # 4. Generar pl_data_<sub_slug>.DataPipeline
        # ---------------------------------------------------------------------
        pipeline_name = f"pl_data_{sub_slug}"
        pipeline_dir = os.path.join(bronze_dir, f"{pipeline_name}.DataPipeline")
        os.makedirs(pipeline_dir, exist_ok=True)

        with open(os.path.join(pipeline_dir, ".platform"), "w", encoding="utf-8") as f:
            json.dump({
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
                "metadata": {"type": "DataPipeline", "displayName": pipeline_name},
                "config": {"version": "2.0", "logicalId": "00000000-0000-0000-0000-000000000000"}
            }, f, indent=2)

        sample_pl_path = os.path.join(
            self.repo_root, "templates", "sample_fabric_items",
            "pl_data_rondas_.DataPipeline", "pipeline-content.json"
        )
        if os.path.exists(sample_pl_path):
            with open(sample_pl_path, "r", encoding="utf-8") as f:
                pl_content = json.load(f)
            pl_content["properties"]["parameters"] = {
                "config_file_path": {
                    "type": "string",
                    "defaultValue": config_fabric_path
                },
                "metadata_table_name": {
                    "type": "string",
                    "defaultValue": metadata_table_name
                }
            }
        else:
            pl_content = {"properties": {"activities": [], "parameters": {}}}

        with open(os.path.join(pipeline_dir, "pipeline-content.json"), "w", encoding="utf-8") as f:
            json.dump(pl_content, f, indent=2, ensure_ascii=False)

        return {
            "config_yml": config_yml_path,
            "tables_config": config_json_path,
            "upsert_nb_dir": upsert_nb_dir,
            "postscript_nb_dir": post_nb_dir,
            "pipeline_dir": pipeline_dir
        }

    @staticmethod
    def _write_notebook(nb_dir: str, nb_name: str, cells: List[Dict[str, Any]]):
        nb_content = {
            "cells": cells,
            "metadata": {"language_info": {"name": "python"}},
            "nbformat": 4,
            "nbformat_minor": 2
        }
        with open(os.path.join(nb_dir, "notebook-content.ipynb"), "w", encoding="utf-8") as f:
            json.dump(nb_content, f, indent=2, ensure_ascii=False)
        with open(os.path.join(nb_dir, ".platform"), "w", encoding="utf-8") as f:
            json.dump({
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
                "metadata": {"type": "Notebook", "displayName": nb_name},
                "config": {"version": "2.0", "logicalId": "00000000-0000-0000-0000-000000000000"}
            }, f, indent=2)
