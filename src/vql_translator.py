"""
VQL Translator & Bridge Matrix Builder (Sabor 2 / Sabor 4 - Capa Gold Microsoft Fabric).

Parsea archivos VQL exportados localmente (Denodo), identifica datasources, wrappers JDBC,
base views (bv_*) y report views (rv_*), cruza el linaje de 1er Salto contra
fuentes_synapse.parquet y traduce vistas VQL a T-SQL aplicando las reglas oficiales de
VQLToFabric (knowledge/funciones-vql-tsql.md y knowledge/patrones-base.md).

Regla de seguridad:
- Nunca se conecta a Denodo ni ejecuta DDL/DML contra Microsoft Fabric.
- Genera artefactos propuestos (ddl/*.sql, ledger/*.md, matriz_puente_*.md) sujetos a
  compuerta humana antes del despliegue.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd


@dataclass
class VqlDatasource:
    name: str
    kind: str
    database_uri: str = ""


@dataclass
class VqlWrapper:
    name: str
    datasource_name: str
    schema_name: str
    relation_name: str
    has_wrapper_variables: bool = False
    raw_block: str = ""


@dataclass
class VqlBaseView:
    name: str
    wrapper_name: str
    datasource_name: str
    schema_name: str
    relation_name: str
    description: str = ""
    columns: List[str] = field(default_factory=list)
    raw_block: str = ""


@dataclass
class VqlReportView:
    name: str
    description: str
    folder: str
    base_views_referenced: List[str]
    has_parameters: bool
    has_join: bool
    has_where: bool
    functions_used: List[str]
    select_sql: str
    raw_block: str


@dataclass
class VqlProjectAnalysis:
    product: str
    vql_files: List[str]
    sabor: str
    datasources: Dict[str, VqlDatasource]
    wrappers: Dict[str, VqlWrapper]
    base_views: Dict[str, VqlBaseView]
    report_views: Dict[str, VqlReportView]


def _clean_ident(raw: str) -> str:
    return raw.strip().strip('"').strip("'")


def _extract_statement_blocks(text: str, start_pattern: str) -> List[str]:
    """Extrae sentencias completas terminadas en ';' que coinciden con start_pattern."""
    blocks: List[str] = []
    for m in re.finditer(start_pattern, text, re.IGNORECASE | re.MULTILINE):
        start = m.start()
        in_single = False
        in_double = False
        end = len(text)
        i = start
        while i < len(text):
            ch = text[i]
            if ch == "'" and not in_double:
                if in_single and i + 1 < len(text) and text[i + 1] == "'":
                    i += 2
                    continue
                in_single = not in_single
            elif ch == '"' and not in_single:
                in_double = not in_double
            elif ch == ";" and not in_single and not in_double:
                end = i + 1
                break
            i += 1
        blocks.append(text[start:end].strip())
    return blocks


def parse_vql_directory(vql_dir: str, product: str = "PRODUCTO") -> VqlProjectAnalysis:
    """Parsea todos los archivos .vql de un directorio local sin conectarse a Denodo."""
    vql_path = Path(vql_dir)
    if not vql_path.exists():
        raise FileNotFoundError(f"Directorio VQL no encontrado: {vql_dir}")

    files = sorted(vql_path.glob("*.vql"))
    if not files:
        raise FileNotFoundError(f"No se encontraron archivos .vql en: {vql_dir}")

    datasources: Dict[str, VqlDatasource] = {}
    wrappers: Dict[str, VqlWrapper] = {}
    base_views: Dict[str, VqlBaseView] = {}
    report_views: Dict[str, VqlReportView] = {}

    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")

        # 1. Datasources
        for blk in _extract_statement_blocks(text, r"CREATE\s+OR\s+REPLACE\s+DATASOURCE\s+"):
            m = re.match(r"CREATE\s+OR\s+REPLACE\s+DATASOURCE\s+(\w+)\s+([^\s(]+)", blk, re.IGNORECASE)
            if not m:
                continue
            kind, name = m.group(1), _clean_ident(m.group(2))
            uri_m = re.search(r"DATABASEURI\s*=\s*'([^']*)'", blk, re.IGNORECASE)
            datasources[name.lower()] = VqlDatasource(
                name=name,
                kind=kind.upper(),
                database_uri=uri_m.group(1) if uri_m else "",
            )

        # 2. Wrappers JDBC
        for blk in _extract_statement_blocks(text, r"CREATE\s+OR\s+REPLACE\s+WRAPPER\s+"):
            m = re.match(r"CREATE\s+OR\s+REPLACE\s+WRAPPER\s+\w+\s+(\"[^\"]+\"|[^\s(]+)", blk, re.IGNORECASE)
            if not m:
                continue
            wname = _clean_ident(m.group(1))
            ds_m = re.search(r"DATASOURCENAME\s*=\s*([^\s\r\n]+)", blk, re.IGNORECASE)
            sch_m = re.search(r"SCHEMANAME\s*=\s*'([^']*)'", blk, re.IGNORECASE)
            rel_m = re.search(r"RELATIONNAME\s*=\s*'([^']*)'", blk, re.IGNORECASE)
            sch_val = sch_m.group(1) if sch_m else ""
            rel_val = rel_m.group(1) if rel_m else ""
            if not rel_val:
                sql_m = re.search(r"SQLSENTENCE\s*=\s*'([^']*)'", blk, re.IGNORECASE | re.DOTALL)
                if sql_m:
                    from_m = re.search(
                        r"\bFROM\s+(?:\[?([A-Za-z0-9_]+)\]?\.)?\[?([A-Za-z0-9_ÁÉÍÓÚÜÑáéíóúüñ]+)\]?",
                        sql_m.group(1),
                        re.IGNORECASE,
                    )
                    if from_m:
                        sch_val = sch_val or (from_m.group(1) or "")
                        rel_val = from_m.group(2)
            has_var = "ISWRAPPERVARIABLE" in blk.upper() or "OBL ONE" in blk.upper()
            wrappers[wname.lower()] = VqlWrapper(
                name=wname,
                datasource_name=_clean_ident(ds_m.group(1)) if ds_m else "",
                schema_name=sch_val,
                relation_name=rel_val,
                has_wrapper_variables=has_var,
                raw_block=blk,
            )

        # 3. Base Views (CREATE OR REPLACE TABLE bv_...)
        for blk in _extract_statement_blocks(text, r"CREATE\s+OR\s+REPLACE\s+TABLE\s+"):
            m = re.match(r"CREATE\s+OR\s+REPLACE\s+TABLE\s+(\"[^\"]+\"|[^\s(]+)", blk, re.IGNORECASE)
            if not m:
                continue
            bv_name = _clean_ident(m.group(1))
            desc_m = re.search(r"DESCRIPTION\s*=\s*'([^']*)'", blk, re.IGNORECASE)
            sm_m = re.search(r"ADD\s+SEARCHMETHOD\s+(\"[^\"]+\"|[^\s(]+)", blk, re.IGNORECASE)
            w_ref = _clean_ident(sm_m.group(1)) if sm_m else ""
            w_obj = wrappers.get(w_ref.lower())

            # Extraer nombres de columnas declarados antes del cierre de definición de tabla
            cols: List[str] = []
            col_block_m = re.search(r"I18N\s+\w+\s*\((.*?)\)\s*FOLDER\s*=", blk, re.DOTALL | re.IGNORECASE)
            if col_block_m:
                for cm in re.finditer(r'^\s*(?:"([^"]+)"|([a-zA-Z_][a-zA-Z0-9_]*))\s*:', col_block_m.group(1), re.MULTILINE):
                    cols.append(cm.group(1) or cm.group(2))

            base_views[bv_name.lower()] = VqlBaseView(
                name=bv_name,
                wrapper_name=w_ref,
                datasource_name=w_obj.datasource_name if w_obj else "",
                schema_name=w_obj.schema_name if w_obj else "",
                relation_name=w_obj.relation_name if w_obj else "",
                description=desc_m.group(1).strip() if desc_m else "",
                columns=cols,
                raw_block=blk,
            )

        # 4. Report / Derived Views (CREATE OR REPLACE VIEW ...)
        for blk in _extract_statement_blocks(text, r"CREATE\s+OR\s+REPLACE\s+(?:INTERFACE\s+)?VIEW\s+"):
            m = re.match(r"CREATE\s+OR\s+REPLACE\s+(?:INTERFACE\s+)?VIEW\s+(\"[^\"]+\"|[^\s(]+)", blk, re.IGNORECASE)
            if not m:
                continue
            rv_name = _clean_ident(m.group(1))
            folder_m = re.search(r"FOLDER\s*=\s*'([^']*)'", blk, re.IGNORECASE)
            desc_m = re.search(r"DESCRIPTION\s*=\s*'([^']*)'", blk, re.IGNORECASE)
            as_m = re.search(r"\bAS\s+(SELECT\b.*);$", blk, re.DOTALL | re.IGNORECASE)
            select_sql = as_m.group(1).strip() if as_m else ""

            refs = re.findall(r"\b(?:FROM|JOIN)\s+([a-zA-Z0-9_.\"]+)", select_sql, re.IGNORECASE)
            clean_refs = []
            for r in refs:
                part = r.split(".")[-1].strip('"')
                if part and part.lower() not in [x.lower() for x in clean_refs]:
                    clean_refs.append(part)

            funcs = sorted({
                fn.lower()
                for fn in re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", select_sql)
                if fn.upper() not in {
                    "SELECT", "FROM", "WHERE", "AND", "OR", "IN", "NOT", "AS",
                    "CASE", "WHEN", "THEN", "ELSE", "END", "ON", "OVER",
                }
            })

            report_views[rv_name.lower()] = VqlReportView(
                name=rv_name,
                description=desc_m.group(1).strip() if desc_m else "",
                folder=folder_m.group(1) if folder_m else "",
                base_views_referenced=clean_refs,
                has_parameters="USING PARAMETERS" in blk.upper(),
                has_join=bool(re.search(r"\bJOIN\b", select_sql, re.IGNORECASE)),
                has_where=bool(re.search(r"\bWHERE\b", select_sql, re.IGNORECASE)),
                functions_used=funcs,
                select_sql=select_sql,
                raw_block=blk,
            )

    # Clasificación automática de Sabor según Guía Arquitectónica Gold
    is_synapse = any(
        "synapse" in ds.name.lower() or ".database.windows.net" in ds.database_uri.lower()
        for ds in datasources.values()
    )
    sabor = "Sabor 4: Híbrido Synapse + Denodo" if is_synapse else "Sabor 2: Vistas Denodo (DQL/VQL)"

    return VqlProjectAnalysis(
        product=product,
        vql_files=[str(f) for f in files],
        sabor=sabor,
        datasources=datasources,
        wrappers=wrappers,
        base_views=base_views,
        report_views=report_views,
    )


def _replace_double_quoted_identifiers(sql: str) -> str:
    """Convierte identificadores "COL" a [COL] respetando literales entre comillas simples."""
    out: List[str] = []
    i = 0
    in_single = False
    while i < len(sql):
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < len(sql) and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
            i += 1
        elif ch == '"' and not in_single:
            j = sql.find('"', i + 1)
            if j == -1:
                out.append(ch)
                i += 1
            else:
                ident = sql[i + 1 : j]
                out.append(f"[{ident}]")
                i = j + 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _rewrite_binary_func(sql: str, func_name: str, builder) -> str:
    """Reescribe llamadas a funciones binarias func_name(arg1, arg2) soportando paréntesis anidados."""
    pattern = re.compile(rf"\b{re.escape(func_name)}\s*\(", re.IGNORECASE)
    pos = 0
    while True:
        m = pattern.search(sql, pos)
        if not m:
            break
        open_idx = m.end() - 1
        depth = 0
        in_single = False
        comma_idx = -1
        close_idx = -1
        i = open_idx
        while i < len(sql):
            ch = sql[i]
            if ch == "'":
                if in_single and i + 1 < len(sql) and sql[i + 1] == "'":
                    i += 2
                    continue
                in_single = not in_single
            elif not in_single:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        close_idx = i
                        break
                elif ch == "," and depth == 1 and comma_idx == -1:
                    comma_idx = i
            i += 1
        if comma_idx == -1 or close_idx == -1:
            pos = m.end()
            continue
        arg1 = sql[open_idx + 1 : comma_idx].strip()
        arg2 = sql[comma_idx + 1 : close_idx].strip()
        replacement = builder(arg1, arg2)
        sql = sql[: m.start()] + replacement + sql[close_idx + 1 :]
        pos = m.start() + len(replacement)
    return sql


def _translate_vql_functions(sql: str) -> Tuple[str, List[str]]:
    """Traduce funciones VQL a T-SQL según VQLToFabric/knowledge/funciones-vql-tsql.md."""
    alerts: List[str] = []
    res = sql

    # current_date() -> CAST(GETDATE() AS DATE)
    if re.search(r"\bcurrent_date\s*\(\s*\)", res, re.IGNORECASE):
        res = re.sub(r"\bcurrent_date\s*\(\s*\)", "CAST(GETDATE() AS DATE)", res, flags=re.IGNORECASE)
        alerts.append("P25: Uso de `current_date()` traducido a `CAST(GETDATE() AS DATE)` (evaluación dinámica por fecha de ejecución).")

    # current_timestamp() / now() -> GETDATE()
    if re.search(r"\b(?:current_timestamp|now)\s*\(\s*\)", res, re.IGNORECASE):
        res = re.sub(r"\b(?:current_timestamp|now)\s*\(\s*\)", "GETDATE()", res, flags=re.IGNORECASE)
        alerts.append("P25: Uso de timestamp actual traducido a `GETDATE()`.")

    # addyear/addmonth/addday con soporte de paréntesis anidados
    for vql_fn, unit in [("addyear", "YEAR"), ("addmonth", "MONTH"), ("addday", "DAY")]:
        res = _rewrite_binary_func(res, vql_fn, lambda a, b, u=unit: f"DATEADD({u}, {b}, {a})")

    # getyear / getmonth / getday -> YEAR / MONTH / DAY
    res = re.sub(r"\bgetyear\s*\(", "YEAR(", res, flags=re.IGNORECASE)
    res = re.sub(r"\bgetmonth\s*\(", "MONTH(", res, flags=re.IGNORECASE)
    res = re.sub(r"\bgetday\s*\(", "DAY(", res, flags=re.IGNORECASE)

    # nvl / substr
    res = re.sub(r"\bnvl\s*\(", "COALESCE(", res, flags=re.IGNORECASE)
    res = re.sub(r"\bsubstr\s*\(", "SUBSTRING(", res, flags=re.IGNORECASE)

    # Detección de patrones de riesgo (patrones-base.md)
    if re.search(r"\bgetdaysbetween\s*\(", res, re.IGNORECASE):
        alerts.append("P23: Detectado `getdaysbetween()` — requiere revisión manual de truncamiento de horas vs `DATEDIFF(DAY, ...)`.")
    if re.search(r"\bIN\s*\(\s*SELECT\b", res, re.IGNORECASE):
        alerts.append("P09: Detectado semi-join `IN (SELECT ...)` — no degradar a JOIN sin deduplicar.")
    if "||" in res:
        alerts.append("CONCAT/NULL: Detectado operador `||` en VQL — validar si se requiere propagación de NULL (`+`) o `CONCAT()`.")

    return res, alerts


def _format_select_tsql(sql: str) -> str:
    """Da formato legible a un SELECT T-SQL sin alterar nombres ni lógica de negocio."""
    sql = re.sub(r"\s+", " ", sql).strip()
    m = re.match(r"^SELECT\s+(.*?)\s+FROM\s+(.*?)(?:\s+WHERE\s+(.*))?$", sql, re.IGNORECASE)
    if not m:
        return sql

    select_part, from_part, where_part = m.group(1), m.group(2), m.group(3)

    # Separar columnas respetando paréntesis y comillas simples
    cols: List[str] = []
    cur: List[str] = []
    depth = 0
    in_single = False
    i = 0
    while i < len(select_part):
        ch = select_part[i]
        if ch == "'":
            in_single = not in_single
            cur.append(ch)
        elif not in_single and ch == "(":
            depth += 1
            cur.append(ch)
        elif not in_single and ch == ")":
            depth = max(0, depth - 1)
            cur.append(ch)
        elif not in_single and depth == 0 and ch == ",":
            cols.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    if cur:
        cols.append("".join(cur).strip())

    formatted = "SELECT\n    " + ",\n    ".join(cols) + f"\nFROM {from_part.strip()}"
    if where_part:
        formatted += f"\nWHERE {where_part.strip()}"
    return formatted


def translate_report_view_to_tsql(
    rv: VqlReportView,
    analysis: VqlProjectAnalysis,
    report_schema: str,
    source_lakehouse: str,
    source_schema: str,
    source_table_map: Optional[Dict[str, str]] = None,
) -> Tuple[str, List[str]]:
    """
    Traduce una Report View de Denodo a DDL T-SQL de Fabric Warehouse.
    Aplica el principio de Paridad Funcional Homóloga (sin alterar filtros ni nombres).
    """
    sql = rv.select_sql
    alerts: List[str] = []

    if rv.has_parameters:
        alerts.append("P01/P02/P08/P14: La vista contiene `USING PARAMETERS` — requiere clasificación y resolución humana antes de desplegar.")

    # Reemplazar referencias a common_sources."<bv>" o <bv> por alias [src] y 3-part name en FROM
    from .utils import to_snake

    alias_map: Dict[str, str] = {}
    bv_refs_only = [
        ref for ref in rv.base_views_referenced
        if ref.lower() in analysis.base_views or ref.lower() not in analysis.report_views
    ]
    # También incluir cualquier common_sources."<bv>" presente en el SQL aunque no estuviera en base_views_referenced
    for cs_m in re.finditer(r'\bcommon_sources\."([^"]+)"', sql, re.IGNORECASE):
        cand = cs_m.group(1)
        if cand.lower() not in [r.lower() for r in bv_refs_only]:
            bv_refs_only.append(cand)

    for idx, bv_ref in enumerate(bv_refs_only):
        bv_obj = analysis.base_views.get(bv_ref.lower())
        syn_rel = bv_obj.relation_name if bv_obj and bv_obj.relation_name else bv_ref
        target_tbl = (source_table_map or {}).get(bv_ref.lower()) or to_snake(syn_rel)
        alias = "src" if len(bv_refs_only) == 1 else f"src_{idx + 1}"
        alias_map[bv_ref.lower()] = alias

        three_part = f"[{source_lakehouse}].[{source_schema}].[{target_tbl}]"
        # Reemplazar calificaciones de columna: common_sources."bv_x"."COL" -> src."COL"
        sql = re.sub(
            rf'(?:"?[a-zA-Z0-9_]+"?\.)?"?{re.escape(bv_ref)}"?\s*\.',
            f"{alias}.",
            sql,
            flags=re.IGNORECASE,
        )
        # Reemplazar tabla en FROM / JOIN
        sql = re.sub(
            rf'(\b(?:FROM|JOIN)\s+)(?:"?[a-zA-Z0-9_]+"?\.)?"?{re.escape(bv_ref)}"?(?=\s|$|;|,)',
            rf"\1{three_part} AS {alias}",
            sql,
            flags=re.IGNORECASE,
        )
        # Normalizar columnas fuente en Silver a snake_case manteniendo el AS [Alias] intacto
        sql = re.sub(
            rf'\b({re.escape(alias)})\."([^"]+)"',
            lambda m: f'{m.group(1)}.[{to_snake(m.group(2))}]',
            sql,
        )

    # Calificar referencias a otras Report Views (ej. be_syn_*) con [report_schema]
    for other_rv in analysis.report_views.values():
        if other_rv.name.lower() == rv.name.lower():
            continue
        sql = re.sub(
            rf'(\b(?:FROM|JOIN)\s+)(?!"?{re.escape(report_schema)}"?\.)"?{re.escape(other_rv.name)}"?(?=\s|$|;|,)',
            rf"\1[{report_schema}].[{other_rv.name}]",
            sql,
            flags=re.IGNORECASE,
        )

    sql = _replace_double_quoted_identifiers(sql)
    sql, fn_alerts = _translate_vql_functions(sql)
    alerts.extend(fn_alerts)

    # Eliminar ORDER BY final si existiera sin TOP
    if re.search(r"\bORDER\s+BY\b", sql, re.IGNORECASE) and not re.search(r"\bSELECT\s+TOP\b", sql, re.IGNORECASE):
        sql = re.sub(r"\s+ORDER\s+BY\s+.*$", "", sql, flags=re.IGNORECASE)
        alerts.append("ORDER BY eliminado de la definición de vista (T-SQL no permite ORDER BY sin TOP en vistas).")

    formatted_select = _format_select_tsql(sql)

    header_lines = [
        "-- ==============================================================================",
        f"-- Vista Gold Fabric Warehouse : [{report_schema}].[{rv.name}]",
        f"-- Producto                    : {analysis.product} ({analysis.sabor})",
        f"-- Generado                    : {date.today().isoformat()} (Propuesta estática — Compuerta humana)",
        "-- Principio                   : Paridad Funcional Homóloga (sin alterar filtros ni columnas)",
    ]
    if rv.description:
        clean_desc = rv.description.replace("\n", " ").strip()
        header_lines.append(f"-- Descripción VQL             : {clean_desc}")
    if alerts:
        header_lines.append("-- Alertas / Patrones          :")
        for a in alerts:
            header_lines.append(f"--   * {a}")
    header_lines.append("-- ==============================================================================")

    ddl = "\n".join(header_lines) + f"\nCREATE OR ALTER VIEW [{report_schema}].[{rv.name}] AS\n{formatted_select};\nGO\n"
    return ddl, alerts


def generate_ledger_markdown(
    rv: VqlReportView,
    analysis: VqlProjectAnalysis,
    ddl_sql: str,
    alerts: List[str],
    report_schema: str,
    synapse_lineage: List[Dict[str, str]],
) -> str:
    """Genera el archivo ledger/{vista}.md siguiendo el estándar de VQLToFabric."""
    deps_lines = []
    for bv_ref in rv.base_views_referenced:
        bv_obj = analysis.base_views.get(bv_ref.lower())
        if bv_obj:
            deps_lines.append(
                f"- `{rv.name}` → `{bv_obj.name}` → `{bv_obj.datasource_name}` (`{bv_obj.schema_name}.{bv_obj.relation_name}`)"
            )
            for syn in synapse_lineage:
                deps_lines.append(
                    f"  - 1er Salto Synapse (`{syn.get('tipo_objeto', '')}`): `{syn.get('objeto_fuente_original', '')}` ({syn.get('pipeline_carga', '')})"
                )
        else:
            deps_lines.append(f"- `{rv.name}` → `{bv_ref}` (⚠️ no encontrada en VQL local)")

    alerts_md = "\n".join(f"- {a}" for a in alerts) if alerts else "- Sin alertas de riesgo detectadas estáticamente."

    return f"""# Ledger de Migración: `{rv.name}`

- **Estado:** `ddl_propuesto`
- **Producto:** `{analysis.product}`
- **Sabor:** `{analysis.sabor}`
- **Fecha:** `{date.today().isoformat()}`
- **Destino propuesto:** `[{report_schema}].[{rv.name}]`

## 1. Cadena de Dependencias (VQL + 1er Salto Synapse)
{chr(10).join(deps_lines)}

## 2. Diagnóstico de Traducción y Patrones (`VQLToFabric`)
- **Parámetros (`USING PARAMETERS`):** `{"Sí" if rv.has_parameters else "No"}`
- **JOINs en Denodo:** `{"Sí" if rv.has_join else "No"}`
- **Filtros (`WHERE`) en Denodo:** `{"Sí" if rv.has_where else "No"}`
- **Funciones VQL detectadas:** `{", ".join(rv.functions_used) if rv.functions_used else "Ninguna"}`

### Alertas y Observaciones
{alerts_md}

## 3. VQL Original (Solo Lectura Local)
```sql
{rv.raw_block}
```

## 4. DDL T-SQL Propuesto (Compuerta Humana — No Desplegado)
```sql
{ddl_sql.strip()}
```

## 5. Consultas Sugeridas de Validación (Solo Lectura)
```sql
-- Verificar metadatos en Fabric Warehouse antes/después del despliegue:
SELECT COLUMN_NAME, DATA_TYPE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = '{report_schema}' AND TABLE_NAME = '{rv.name}';

-- Comparación 90/10 (ejecutar tras despliegue manual en DEV):
SELECT COUNT(*) AS total_registros FROM [{report_schema}].[{rv.name}];
```
"""


def load_synapse_lineage_for_product(repo_root: str, product: str) -> Dict[str, List[Dict[str, str]]]:
    """Carga el linaje de 1er Salto desde .cache/catalog_cache/fuentes_synapse.parquet agrupado por tabla_synapse."""
    cache_path = Path(repo_root) / ".cache" / "catalog_cache" / "fuentes_synapse.parquet"
    if not cache_path.exists():
        return {}
    df = pd.read_parquet(cache_path)
    if "producto" not in df.columns:
        return {}

    prod_norm = re.sub(r"[^a-z0-9]", "", product.lower())
    mask = df["producto"].astype(str).apply(lambda x: prod_norm in re.sub(r"[^a-z0-9]", "", x.lower()))
    sub = df[mask]
    grouped: Dict[str, List[Dict[str, str]]] = {}
    for _, row in sub.iterrows():
        key = str(row.get("tabla_synapse", "")).strip().lower()
        if not key:
            continue
        grouped.setdefault(key, []).append({
            "esquema": str(row.get("esquema", "")),
            "tabla_synapse": str(row.get("tabla_synapse", "")),
            "tipo_objeto": str(row.get("tipo_objeto", "")),
            "pipeline_carga": str(row.get("pipeline_carga", "")),
            "objeto_fuente_original": str(row.get("objeto_fuente_original", "")),
        })
    return grouped


def generate_bridge_matrix_markdown(
    analysis: VqlProjectAnalysis,
    synapse_lineage: Dict[str, List[Dict[str, str]]],
    silver_status_map: Dict[str, str],
    source_lakehouse: str,
    source_schema: str,
    report_schema: str,
) -> str:
    """Genera la Matriz Puente (Bridge Matrix) exigida por la Guía Gold para Sabor 4."""
    rows = [
        f"# Matriz Puente (Bridge Matrix) — `{analysis.product}`",
        "",
        f"- **Sabor detectado:** {analysis.sabor}",
        f"- **Total Report Views (`rv_*`):** {len(analysis.report_views)}",
        f"- **Total Base Views (`bv_*`):** {len(analysis.base_views)}",
        f"- **Lakehouse / Esquema Shortcut:** `[{source_lakehouse}].[{source_schema}]`",
        f"- **Esquema Gold destino:** `[{report_schema}]`",
        "",
        "| # | Vista Gold (`rv_*`) | Base View (`bv_*`) | Objeto Synapse (1er Salto) | Tablas Base Synapse (`fuentes_synapse`) | Filtro Denodo | Estado Silver/Bronze |",
        "|---|---|---|---|---|---|---|",
    ]

    for idx, rv in enumerate(sorted(analysis.report_views.values(), key=lambda x: x.name), start=1):
        bv_name = rv.base_views_referenced[0] if rv.base_views_referenced else "N/A"
        bv_obj = analysis.base_views.get(bv_name.lower())
        syn_obj = f"{bv_obj.schema_name}.{bv_obj.relation_name}" if bv_obj else "N/A"
        rel_key = bv_obj.relation_name.lower() if bv_obj else ""

        lin_entries = synapse_lineage.get(rel_key, [])
        base_tables = ", ".join(sorted({e["objeto_fuente_original"] for e in lin_entries if e.get("objeto_fuente_original")})) or "Sin linaje adicional"
        filtro = "Sí (WHERE 5 años)" if rv.has_where else "No"
        estado = silver_status_map.get(rel_key, "Pendiente verificar en Fabric")

        rows.append(
            f"| {idx} | `{rv.name}` | `{bv_name}` | `{syn_obj}` | {base_tables} | {filtro} | {estado} |"
        )

    return "\n".join(rows) + "\n"
