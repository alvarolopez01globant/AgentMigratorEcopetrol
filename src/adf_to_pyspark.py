"""
ADF Dataflow -> PySpark Notebook Generator (Sabor 3 & Sabor 4 - Capa Gold Microsoft Fabric).

Lee una exportación local de Azure Data Factory (pipelines/*.json, datasets/*.json, dataflows/*.json)
y genera artefactos nativos de Microsoft Fabric (PROHIBIDO copiar Dataflows legacy):
  1. Especificación de brechas Bronze/Silver (bronze_silver_gap_spec_<producto>.md) con esquemas exactos
     de las fuentes faltantes extraídos de los bloques source(output(...)) de cada Dataflow.
  2. Notebook PySpark generador de dimensión calendario (nb_gld_dim_fecha_<producto>.ipynb) sin Synapse/Blob.
  3. Notebooks PySpark Gold (.ipynb) por cada Dataflow de ADF en orden topológico (Dimensiones -> Hechos -> Aux/Hist),
     leyendo Silver vía OneLake Shortcuts y escribiendo tablas Delta en el Lakehouse Gold.
  4. Definición de Pipeline orquestador Fabric (pl_trf_gold_<producto>.json) respetando el orden de ejecución.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class DataflowSpec:
    name: str
    layer: str  # "01_dim", "02_fact", "03_aux_hist"
    sources: List[Dict[str, Any]] = field(default_factory=list)
    sinks: List[Dict[str, Any]] = field(default_factory=list)
    script_lines: List[str] = field(default_factory=list)
    joins_count: int = 0
    filters_count: int = 0
    derives_count: int = 0


def _classify_layer(df_name: str) -> str:
    n = df_name.lower()
    if "_th_" in n:
        return "02_fact"
    if any(k in n for k in ("_aux_", "_historico_", "_cambios_estado", "_permisos_hijo")):
        return "03_aux_hist"
    return "01_dim"


def _parse_source_schemas(script_lines: List[str]) -> Dict[str, List[Tuple[str, str]]]:
    """Extrae pares (columna, tipo) de cada bloque source(output(...)) ~> Alias."""
    text = "\n".join(script_lines)
    schemas: Dict[str, List[Tuple[str, str]]] = {}
    for m in re.finditer(r"source\s*\(\s*output\s*\((.*?)\).*?~>\s*([a-zA-Z0-9_]+)", text, re.DOTALL):
        cols_raw, alias = m.group(1), m.group(2)
        cols: List[Tuple[str, str]] = []
        for cm in re.finditer(r"([a-zA-Z0-9_]+)\s+as\s+([a-zA-Z0-9_() ,]+)", cols_raw):
            cols.append((cm.group(1).strip(), cm.group(2).strip().rstrip(",")))
        schemas[alias] = cols
    return schemas


def load_adf_export(adf_export_dir: str) -> Dict[str, Any]:
    """Carga datasets, dataflows y pipelines desde una carpeta adf_export/."""
    root = Path(adf_export_dir)
    datasets: Dict[str, Dict[str, Any]] = {}
    for f in sorted((root / "datasets").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        datasets[d["name"]] = d

    dataflows: List[DataflowSpec] = []
    for f in sorted((root / "dataflows").glob("*.json")):
        df = json.loads(f.read_text(encoding="utf-8"))
        tp = df.get("properties", {}).get("typeProperties", {})
        script_lines = tp.get("scriptLines", [])
        script_joined = "\n".join(script_lines)
        spec = DataflowSpec(
            name=df["name"],
            layer=_classify_layer(df["name"]),
            sources=tp.get("sources", []),
            sinks=tp.get("sinks", []),
            script_lines=script_lines,
            joins_count=len(re.findall(r"\bjoin\s*\(", script_joined, re.IGNORECASE)),
            filters_count=len(re.findall(r"\bfilter\s*\(", script_joined, re.IGNORECASE)),
            derives_count=len(re.findall(r"\bderive\s*\(", script_joined, re.IGNORECASE)),
        )
        dataflows.append(spec)

    dataflows.sort(key=lambda x: (x.layer, x.name))
    return {"datasets": datasets, "dataflows": dataflows}


def _make_ipynb(cells: List[Tuple[str, str]]) -> Dict[str, Any]:
    """Construye un notebook Jupyter válido para Microsoft Fabric PySpark."""
    nb_cells = []
    for kind, src in cells:
        lines = [l + "\n" for l in src.splitlines()]
        if lines:
            lines[-1] = lines[-1].rstrip("\n")
        cell: Dict[str, Any] = {
            "cell_type": kind,
            "metadata": {"tags": ["parameters"]} if ("# PARAMETERS" in src and kind == "code") else {},
            "source": lines,
        }
        if kind == "code":
            cell["execution_count"] = None
            cell["outputs"] = []
        nb_cells.append(cell)

    return {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernel_info": {"name": "synapse_pyspark"},
            "kernelspec": {"display_name": "Synapse PySpark", "language": "Python", "name": "synapse_pyspark"},
            "language_info": {"name": "python"},
        },
        "cells": nb_cells,
    }


def generate_dim_fecha_notebook(product: str, gold_lakehouse: str) -> Dict[str, Any]:
    """Genera un Notebook PySpark nativo de Fabric para producir dim_fecha (27 cols) sin Synapse/Blob."""
    md_intro = f"""# `{product}` — Generador Nativo de Dimensión Fecha (`dim_fecha` / `v_fecha`)

Reemplaza el pipeline legado `PL_DIM_FECHA` de Synapse/Blob Storage generando la tabla Delta
`{gold_lakehouse}.dbo.v_fecha` (y `dim_fecha`) directamente en Microsoft Fabric con las 27 columnas
esperadas por Denodo (`rv_syn_dmpd5_fecha_v`)."""

    code_params = f"""# PARAMETERS
lh_gld_target = "{gold_lakehouse}"
schema_gld = "dbo"
anio_inicial = 2015
anio_final = 2035
nombre_proceso = "nb_gld_dim_fecha_{product.lower()}"
"""

    code_logic = """from pyspark.sql import functions as F

df_dates = spark.sql(f\"\"\"
    SELECT explode(sequence(to_date('{anio_inicial}-01-01'), to_date('{anio_final}-12-31'), interval 1 day)) AS FECHA
\"\"\")

df_dim_fecha = (
    df_dates
    .withColumn("FECHA_KEY", F.date_format("FECHA", "yyyyMMdd").cast("int"))
    .withColumn("IDMES", F.date_format("FECHA", "yyyyMM").cast("int"))
    .withColumn("ANIO", F.year("FECHA"))
    .withColumn("SEMESTRE", F.when(F.month("FECHA") <= 6, F.lit(1)).otherwise(F.lit(2)))
    .withColumn("ANIOSEMESTRE", F.concat_ws("-", F.col("ANIO"), F.col("SEMESTRE")))
    .withColumn("TRIMESTRE", F.quarter("FECHA"))
    .withColumn("ANIOTRIMESTRE", F.concat_ws("-", F.col("ANIO"), F.col("TRIMESTRE")))
    .withColumn("MES", F.month("FECHA"))
    .withColumn("MESNOMBRE", F.date_format("FECHA", "MMMM"))
    .withColumn("MESNOMBRECORTO", F.date_format("FECHA", "MMM"))
    .withColumn("ANIOMES", F.date_format("FECHA", "yyyy-MM"))
    .withColumn("ANIOMESNOMBRE", F.concat_ws("-", F.col("ANIO"), F.date_format("FECHA", "MMMM")))
    .withColumn("ANIOMESNOMBRECORTO", F.concat_ws("-", F.col("ANIO"), F.date_format("FECHA", "MMM")))
    .withColumn("SEMANADELANIO", F.weekofyear("FECHA"))
    .withColumn("DIADELANIO", F.dayofyear("FECHA"))
    .withColumn("DIADELMES", F.dayofmonth("FECHA"))
    .withColumn("DIADELASEMANA", F.dayofweek("FECHA"))
    .withColumn("DIADELASEMANANOMBRE", F.date_format("FECHA", "EEEE"))
    .withColumn("DIADELASEMANANOMBRECORTO", F.date_format("FECHA", "EEE"))
    .withColumn("ESFINDEANIO", F.when((F.month("FECHA") == 12) & (F.dayofmonth("FECHA") == 31), F.lit(1)).otherwise(F.lit(0)))
    .withColumn("ESFINDEMES", F.when(F.col("FECHA") == F.last_day("FECHA"), F.lit(1)).otherwise(F.lit(0)))
    .withColumn("ESFINDESEMANA", F.when(F.dayofweek("FECHA").isin(1, 7), F.lit(1)).otherwise(F.lit(0)))
    .withColumn("ESDIAHABIL", F.when(~F.dayofweek("FECHA").isin(1, 7), F.lit(1)).otherwise(F.lit(0)))
    .withColumn("ESFERIADONACIONAL", F.lit(0))
    .withColumn("ESANIOBISIESTO", F.when(((F.col("ANIO") % 4 == 0) & (F.col("ANIO") % 100 != 0)) | (F.col("ANIO") % 400 == 0), F.lit(1)).otherwise(F.lit(0)))
    .withColumn("fecha_creacion", F.current_timestamp())
    .withColumn("fecha_actualizacion", F.current_timestamp())
    .withColumn("nombre_proceso", F.lit(nombre_proceso))
)

df_dim_fecha.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.dim_fecha")
df_dim_fecha.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.v_fecha")
print(f"[OK] dim_fecha / v_fecha generada: {df_dim_fecha.count()} registros ({anio_inicial}-{anio_final})")
"""
    return _make_ipynb([("markdown", md_intro), ("code", code_params), ("code", code_logic)])


def _build_dataflow_notebook(
    spec: DataflowSpec,
    product: str,
    silver_lakehouse: str,
    gold_lakehouse: str,
    datasets: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """Construye un Notebook PySpark de Fabric que reemplaza un Dataflow legacy de ADF."""
    schemas = _parse_source_schemas(spec.script_lines)
    sink_ds_name = spec.sinks[0].get("dataset", {}).get("referenceName", spec.name) if spec.sinks else spec.name
    target_table = re.sub(r"^ds_syn_", "", sink_ds_name, flags=re.IGNORECASE).lower()

    md_header = f"""# `{product}` — Reemplazo PySpark de Dataflow `{spec.name}` (Capa Gold)

- **Capa:** `{spec.layer}` | **Destino Gold:** `{gold_lakehouse}.dbo.{target_table}`
- **Complejidad detectada en ADF:** `{spec.joins_count}` JOINs, `{spec.filters_count}` Filters, `{spec.derives_count}` Derived Columns.
- **Regla de Gobernanza:** Reemplaza Dataflow legacy de ADF por PySpark nativo en Fabric leyendo Silver vía **OneLake Shortcuts** (Paridad Funcional Homóloga)."""

    code_params = f"""# PARAMETERS
lh_slv_source = "{silver_lakehouse}"
lh_gld_target = "{gold_lakehouse}"
schema_slv = "dbo"
schema_gld = "dbo"
origen = "PTWJ5"
nombre_proceso = "nb_gld_{spec.name.lower()}"
"""

    read_lines = ["from pyspark.sql import functions as F", "from pyspark.sql.window import Window", "", "# 1. Lectura de fuentes (OneLake Shortcuts Silver / Tablas Gold previas)"]
    for idx, src in enumerate(spec.sources):
        sname = src.get("name", f"src_{idx}")
        ds_ref = src.get("dataset", {}).get("referenceName", "")
        var_name = f"df_{re.sub(r'[^a-z0-9_]', '_', sname.lower())}"
        if ds_ref.lower().startswith("ds_syn_"):
            tbl = re.sub(r"^ds_syn_", "", ds_ref, flags=re.IGNORECASE).lower()
            read_lines.append(f'{var_name} = spark.table(f"{{lh_gld_target}}.{{schema_gld}}.{tbl}")  # Gold previa ({ds_ref})')
        else:
            ds_obj = datasets.get(ds_ref, {})
            loc = ds_obj.get("properties", {}).get("typeProperties", {}).get("location", {})
            fn = loc.get("fileName", ds_ref)
            if isinstance(fn, dict):
                fn = ds_ref
            tbl_guess = re.sub(r"\.parquet$", "", str(fn), flags=re.IGNORECASE).lower()
            read_lines.append(f'{var_name} = spark.table(f"{{lh_slv_source}}.{{schema_slv}}.{tbl_guess}")  # Silver shortcut ({ds_ref})')

    script_preview = "\n".join(spec.script_lines[:120])
    if len(spec.script_lines) > 120:
        script_preview += f"\n# ... ({len(spec.script_lines) - 120} líneas adicionales en adf_export/dataflows/{spec.name}.json)"

    md_adf_ref = f"""## 2. Lógica Exacta Extraída del Dataflow ADF `{spec.name}`
```text
{script_preview}
```"""

    first_src_var = f"df_{re.sub(r'[^a-z0-9_]', '_', spec.sources[0].get('name', 'src_0').lower())}" if spec.sources else "None"
    code_transform = f"""# 3. Transformación PySpark (replicar exactamente JOINs, filtros y derivaciones del bloque ADF arriba)
# TODO (Compuerta de ingeniería): Completar/validar las reglas de JOIN/HashKey del bloque ADF para '{spec.name}'
df_result = (
    {first_src_var}
    .withColumn("fecha_creacion", F.current_timestamp())
    .withColumn("fecha_actualizacion", F.current_timestamp())
    .withColumn("nombre_proceso", F.lit(nombre_proceso))
)

# 4. Escritura Delta en Lakehouse Gold
target_fqn = f"{{lh_gld_target}}.{{schema_gld}}.{target_table}"
df_result.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(target_fqn)
print(f"[OK] {{target_fqn}} actualizada: {{df_result.count()}} registros")
"""

    return _make_ipynb([
        ("markdown", md_header),
        ("code", code_params),
        ("code", "\n".join(read_lines)),
        ("markdown", md_adf_ref),
        ("code", code_transform),
    ])


def generate_gold_pyspark_from_adf(
    product: str,
    adf_export_dir: str,
    output_gold_dir: str,
    silver_lakehouse: str,
    gold_lakehouse: str,
    existing_silver_tables: List[str],
) -> Dict[str, Any]:
    """Genera especificación de brechas Bronze/Silver, Notebooks PySpark y Pipeline Gold desde ADF."""
    parsed = load_adf_export(adf_export_dir)
    datasets = parsed["datasets"]
    dataflows: List[DataflowSpec] = parsed["dataflows"]

    gold_root = Path(output_gold_dir)
    nb_dir = gold_root / "notebooks"
    nb_dir.mkdir(parents=True, exist_ok=True)

    existing_norm = {t.lower() for t in existing_silver_tables}

    # 1. Consolidar todas las fuentes raw requeridas por los Dataflows y sus columnas
    raw_sources: Dict[str, Dict[str, Any]] = {}
    for spec in dataflows:
        schemas = _parse_source_schemas(spec.script_lines)
        for src in spec.sources:
            ds_ref = src.get("dataset", {}).get("referenceName", "")
            if not ds_ref or ds_ref.lower().startswith("ds_syn_"):
                continue
            ds_obj = datasets.get(ds_ref, {})
            loc = ds_obj.get("properties", {}).get("typeProperties", {}).get("location", {})
            fn = loc.get("fileName", ds_ref)
            if isinstance(fn, dict):
                fn = ds_ref
            tbl_norm = re.sub(r"\.parquet$", "", str(fn), flags=re.IGNORECASE).lower()
            entry = raw_sources.setdefault(tbl_norm, {
                "dataset": ds_ref,
                "path": f"{loc.get('folderPath', '')}/{fn}".strip("/"),
                "in_silver": tbl_norm in existing_norm,
                "used_by": [],
                "columns": schemas.get(src.get("name", ""), []),
            })
            if spec.name not in entry["used_by"]:
                entry["used_by"].append(spec.name)

    # Reporte de brechas Bronze/Silver con columnas exactas
    gap_lines = [
        f"# Especificación de Brechas Bronze & Silver — `{product}` (Apagando Synapse)",
        "",
        f"- **Fecha:** `{date.today().isoformat()}`",
        f"- **Dataflows ADF analizados:** {len(dataflows)}",
        f"- **Fuentes raw detectadas en ADF:** {len(raw_sources)}",
        f"- **Ya cargadas en Silver (`{silver_lakehouse}`):** {sum(1 for v in raw_sources.values() if v['in_silver'])}",
        f"- **Faltantes por cargar a Bronze/Silver:** {sum(1 for v in raw_sources.values() if not v['in_silver'])}",
        "",
        "## Inventario de Fuentes Raw (Oracle `ORACLE_DMPJ5` / ADLS)",
        "| # | Tabla / Fuente Raw | Dataset ADF | Estado en Silver | Usada por Dataflows | Columnas Esperadas (Muestra) |",
        "|---|---|---|---|---|---|",
    ]
    for idx, (tbl, info) in enumerate(sorted(raw_sources.items()), start=1):
        st = "LISTA EN SILVER" if info["in_silver"] else "FALTANTE EN BRONZE/SILVER"
        cols_str = ", ".join(f"`{c}` ({t})" for c, t in info["columns"][:8])
        if len(info["columns"]) > 8:
            cols_str += f" *(+{len(info['columns']) - 8} cols)*"
        gap_lines.append(
            f"| {idx} | `{tbl}` | `{info['dataset']}` | **{st}** | {', '.join(info['used_by'])} | {cols_str or '—'} |"
        )

    gap_file = gold_root / f"bronze_silver_gap_spec_{product.lower()}.md"
    gap_file.write_text("\n".join(gap_lines) + "\n", encoding="utf-8")

    # 2. Notebook dim_fecha nativo
    dim_fecha_path = nb_dir / f"00_nb_gld_dim_fecha_{product.lower()}.ipynb"
    dim_fecha_path.write_text(
        json.dumps(generate_dim_fecha_notebook(product, gold_lakehouse), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # 3. Notebooks PySpark por cada Dataflow
    nb_files: List[str] = [str(dim_fecha_path)]
    pipeline_activities: List[Dict[str, Any]] = [
        {
            "name": f"NB_Gold_Dim_Fecha_{product}",
            "type": "TridentNotebook",
            "description": f"Genera la dimensión calendario dim_fecha / v_fecha en {gold_lakehouse} sin depender de Synapse.",
            "dependsOn": [],
            "typeProperties": {"notebook": dim_fecha_path.stem},
        }
    ]

    dim_act_names: List[str] = [f"NB_Gold_Dim_Fecha_{product}"]
    fact_act_names: List[str] = []

    for spec in dataflows:
        nb_name = f"{spec.layer}_nb_gld_{spec.name.lower()}"
        nb_path = nb_dir / f"{nb_name}.ipynb"
        nb_json = _build_dataflow_notebook(spec, product, silver_lakehouse, gold_lakehouse, datasets)
        nb_path.write_text(json.dumps(nb_json, indent=2, ensure_ascii=False), encoding="utf-8")
        nb_files.append(str(nb_path))

        act_name = f"NB_Gold_{spec.name}"
        deps: List[Dict[str, Any]] = []
        if spec.layer == "02_fact":
            deps = [{"activity": d, "dependencyConditions": ["Succeeded"]} for d in dim_act_names]
            if "th_permiso" not in spec.name.lower():
                deps.append({"activity": "NB_Gold_df_adl_th_permiso", "dependencyConditions": ["Succeeded"]})
            fact_act_names.append(act_name)
        elif spec.layer == "03_aux_hist":
            deps = [{"activity": f_act, "dependencyConditions": ["Succeeded"]} for f_act in fact_act_names]
        else:
            dim_act_names.append(act_name)

        pipeline_activities.append({
            "name": act_name,
            "type": "TridentNotebook",
            "description": f"Ejecuta el notebook PySpark {nb_name} que reemplaza el Dataflow legacy {spec.name}.",
            "dependsOn": deps,
            "typeProperties": {"notebook": nb_name},
        })

    # 4. Pipeline orquestador Fabric Gold
    pipeline_obj = {
        "name": f"pl_trf_gold_{product.lower()}",
        "properties": {
            "description": f"Pipeline orquestador Gold para {product}. Ejecuta notebooks PySpark (reemplazo de 18 Dataflows ADF) en orden Dimensiones -> Hechos -> Auxiliares/Históricos.",
            "activities": pipeline_activities,
        },
    }
    pipe_file = gold_root / f"pl_trf_gold_{product.lower()}.json"
    pipe_file.write_text(json.dumps(pipeline_obj, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "gap_spec_file": str(gap_file),
        "notebooks_dir": str(nb_dir),
        "notebook_files": nb_files,
        "pipeline_file": str(pipe_file),
        "missing_raw_sources": [k for k, v in raw_sources.items() if not v["in_silver"]],
        "ready_raw_sources": [k for k, v in raw_sources.items() if v["in_silver"]],
    }
