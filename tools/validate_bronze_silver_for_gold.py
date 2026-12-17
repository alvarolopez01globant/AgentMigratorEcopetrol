#!/usr/bin/env python
"""
Tool CLI: Validador Pre-Gold de Bronze y Silver para productos VQL/Synapse (Sabor 2 y Sabor 4).

Analiza los archivos .vql locales y el inventario de 1er Salto (fuentes_synapse.parquet),
y verifica si las tablas requeridas existen en:
  1. Artefactos locales (output_artefactos/<subdominio>/bronze y silver)
  2. Microsoft Fabric en vivo (modo SOLO LECTURA vía REST API, si se pasa --workspace-id)

Determina automáticamente si el producto está en:
  - Escenario A (1er Salto en Silver): VM_*/V_* listas -> Shortcuts + VQLToFabric.
  - Escenario B (Solo Tablas Base en Silver): TH_*/DIM_* listas -> Recrear JOINs Synapse en Gold + VQLToFabric.
  - Escenario C (Brechas Bronze/Silver): Faltan tablas por ingestar a Bronze/Silver.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import requests
import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
load_dotenv(PROJECT_ROOT / ".env", override=False)

if sys.stdout.encoding != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

from src.vql_translator import (
    VqlProjectAnalysis,
    load_synapse_lineage_for_product,
    parse_vql_directory,
)


def _norm(name: str) -> str:
    """Normaliza un nombre de tabla para comparación insensible a esquema/corchetes/mayúsculas."""
    clean = str(name).strip().replace("[", "").replace("]", "").replace('"', "")
    if "." in clean:
        clean = clean.split(".")[-1]
    return re.sub(r"[^a-z0-9_]", "", clean.lower())


def _get_fabric_token(scope: str = "https://api.fabric.microsoft.com/.default") -> str:
    try:
        from fabric_cli.core.fab_auth import FabAuth
        return FabAuth().get_access_token([scope])
    except Exception:
        from azure.identity import DefaultAzureCredential
        return DefaultAzureCredential().get_token(scope).token


def _list_lakehouse_tables_onelake(workspace_id: str, lakehouse_id: str, storage_headers: Dict[str, str]) -> List[str]:
    """Lista tablas Delta en Lakehouses con Schemas habilitados vía OneLake DFS API (solo lectura)."""
    tables: List[str] = []
    base = f"https://onelake.dfs.fabric.microsoft.com/{workspace_id}"
    r = requests.get(f"{base}?resource=filesystem&recursive=false&directory={lakehouse_id}/Tables", headers=storage_headers, timeout=60)
    if r.status_code != 200:
        return tables
    for item in r.json().get("paths", []):
        if not item.get("isDirectory"):
            continue
        sub_path = item["name"]
        r2 = requests.get(f"{base}?resource=filesystem&recursive=false&directory={sub_path}", headers=storage_headers, timeout=60)
        if r2.status_code == 200:
            sub_dirs = [p["name"].split("/")[-1] for p in r2.json().get("paths", []) if p.get("isDirectory")]
            if "_delta_log" in sub_dirs:
                tables.append(sub_path.split("/")[-1])
            else:
                tables.extend(sub_dirs)
    return tables


def scan_local_bronze_silver(repo_root: Path, subdomain_slug: Optional[str] = None) -> Dict[str, Any]:
    """Escanea artefactos locales generados en output_artefactos/."""
    out_root = repo_root / "output_artefactos"
    bronze_tables: Set[str] = set()
    silver_tables: Set[str] = set()
    scanned_dirs: List[str] = []

    if not out_root.exists():
        return {"bronze_tables": bronze_tables, "silver_tables": silver_tables, "scanned_dirs": scanned_dirs}

    targets = [out_root / subdomain_slug] if subdomain_slug else [p for p in out_root.iterdir() if p.is_dir()]
    for sub_dir in targets:
        if not sub_dir.exists():
            continue
        scanned_dirs.append(sub_dir.name)
        # Bronze metadata YAMLs
        brz_dir = sub_dir / "bronze"
        if brz_dir.exists():
            for yml_file in brz_dir.glob("*_config_metadata.yml"):
                try:
                    data = yaml.safe_load(yml_file.read_text(encoding="utf-8")) or {}
                    for ent in data.get("SourceEntities", []):
                        for key in ("SinkFileName", "SourceSelectQuery"):
                            val = ent.get(key)
                            if val:
                                if key == "SourceSelectQuery":
                                    m = re.search(r"\bFROM\s+([^\s;]+)", str(val), re.IGNORECASE)
                                    if m:
                                        bronze_tables.add(_norm(m.group(1)))
                                else:
                                    bronze_tables.add(_norm(val))
                except Exception:
                    pass

        # Silver contract YAMLs
        slv_dir = sub_dir / "silver"
        if slv_dir.exists():
            for yml_file in slv_dir.rglob("*.yml"):
                silver_tables.add(_norm(yml_file.stem))
                try:
                    data = yaml.safe_load(yml_file.read_text(encoding="utf-8")) or {}
                    for k in ("table_name", "target_table", "source_table", "nombre_tabla"):
                        if data.get(k):
                            silver_tables.add(_norm(data[k]))
                except Exception:
                    pass

    return {
        "bronze_tables": bronze_tables,
        "silver_tables": silver_tables,
        "scanned_dirs": scanned_dirs,
    }


def scan_live_fabric_workspace(workspace_id: str) -> Dict[str, Any]:
    """Consulta en modo SOLO LECTURA los Lakehouses y tablas Delta de un Workspace en Fabric."""
    token = _get_fabric_token("https://api.fabric.microsoft.com/.default")
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    storage_headers: Optional[Dict[str, str]] = None

    r = requests.get(f"https://api.fabric.microsoft.com/v1/workspaces/{workspace_id}/items", headers=headers, timeout=60)
    r.raise_for_status()
    items = r.json().get("value", [])

    lakehouses = [it for it in items if it.get("type") == "Lakehouse"]
    warehouses = [it for it in items if it.get("type") == "Warehouse"]

    bronze_tables: Set[str] = set()
    silver_tables: Set[str] = set()
    gold_tables: Set[str] = set()
    lh_summary: List[Dict[str, Any]] = []

    for lh in lakehouses:
        lh_id = lh["id"]
        lh_name = lh.get("displayName", "")
        tr = requests.get(
            f"https://api.fabric.microsoft.com/v1/workspaces/{workspace_id}/lakehouses/{lh_id}/tables",
            headers=headers,
            timeout=60,
        )
        tbls: List[str] = []
        if tr.status_code == 200:
            tbls = [t.get("name", "") for t in tr.json().get("data", []) if t.get("name")]
        elif tr.status_code == 400 and "UnsupportedOperationForSchemasEnabledLakehouse" in tr.text:
            if storage_headers is None:
                st_tok = _get_fabric_token("https://storage.azure.com/.default")
                storage_headers = {"Authorization": f"Bearer {st_tok}"}
            tbls = _list_lakehouse_tables_onelake(workspace_id, lh_id, storage_headers)

        lh_summary.append({"name": lh_name, "id": lh_id, "tables_count": len(tbls)})
        lower_lh = lh_name.lower()
        for t in tbls:
            nt = _norm(t)
            if "brz" in lower_lh or "bronze" in lower_lh:
                bronze_tables.add(nt)
            elif "slv" in lower_lh or "silver" in lower_lh:
                silver_tables.add(nt)
            elif "gld" in lower_lh or "gold" in lower_lh:
                gold_tables.add(nt)
            else:
                silver_tables.add(nt)

    return {
        "workspace_id": workspace_id,
        "lakehouses": lh_summary,
        "warehouses": [{"name": w.get("displayName", ""), "id": w["id"]} for w in warehouses],
        "bronze_tables": bronze_tables,
        "silver_tables": silver_tables,
        "gold_tables": gold_tables,
    }


def evaluate_readiness(
    analysis: VqlProjectAnalysis,
    synapse_lineage: Dict[str, List[Dict[str, str]]],
    local_scan: Dict[str, Any],
    live_scan: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evalúa la preparación de Bronze y Silver para los niveles 1 (1er Salto) y 2 (Tablas Base)."""
    all_bronze = set(local_scan["bronze_tables"])
    all_silver = set(local_scan["silver_tables"])
    if live_scan:
        all_bronze |= set(live_scan["bronze_tables"])
        all_silver |= set(live_scan["silver_tables"])

    level1_objects: List[Dict[str, Any]] = []
    level2_base_tables: Set[str] = set()
    silver_status_map: Dict[str, str] = {}

    for bv in sorted(analysis.base_views.values(), key=lambda x: x.name):
        rel = bv.relation_name or bv.name
        rel_norm = _norm(rel)
        in_brz = rel_norm in all_bronze
        in_slv = rel_norm in all_silver

        lin_entries = synapse_lineage.get(rel.lower(), [])
        bases = sorted({e["objeto_fuente_original"] for e in lin_entries if e.get("objeto_fuente_original")})
        bases_in_slv = [b for b in bases if _norm(b) in all_silver]
        for b in bases:
            level2_base_tables.add(b)

        if in_slv:
            status = "LISTA EN SILVER (1er Salto)"
        elif bases and len(bases_in_slv) == len(bases):
            status = "TABLAS BASE EN SILVER (Requiere recrear JOIN Synapse)"
        elif in_brz:
            status = "SOLO EN BRONZE (Falta Silver)"
        else:
            status = "FALTANTE EN BRONZE/SILVER"

        silver_status_map[rel.lower()] = status
        level1_objects.append({
            "base_view": bv.name,
            "synapse_object": f"{bv.schema_name}.{rel}" if bv.schema_name else rel,
            "in_bronze": in_brz,
            "in_silver": in_slv,
            "base_tables_synapse": bases,
            "base_tables_in_silver": bases_in_slv,
            "status": status,
        })

    l1_ready = sum(1 for o in level1_objects if o["in_silver"])
    l2_ready = sum(1 for b in level2_base_tables if _norm(b) in all_silver)

    if level1_objects and l1_ready == len(level1_objects):
        scenario = "ESCENARIO_A_1ER_SALTO_LISTO"
        recommendation = "Todas las vistas/tablas de 1er Salto (VM_*/V_*) existen en Silver. Crear OneLake Shortcuts y desplegar vistas VQLToFabric en Gold."
    elif level2_base_tables and l2_ready == len(level2_base_tables):
        scenario = "ESCENARIO_B_SOLO_TABLAS_BASE"
        recommendation = "Las tablas base (TH_*/DIM_*) existen en Silver, pero no las VM_*/V_*. Recrear JOINs de Synapse en Gold sobre Shortcuts Silver y montar encima las vistas VQLToFabric."
    else:
        scenario = "ESCENARIO_C_BRECHA_BRONZE_SILVER"
        recommendation = (
            f"Faltan objetos por ingestar o validar en vivo en Fabric: "
            f"Nivel 1 (VM_*/V_*) en Silver = {l1_ready}/{len(level1_objects)}, "
            f"Nivel 2 (TH_*/DIM_*) en Silver = {l2_ready}/{len(level2_base_tables)}. "
            "Verifica contra Fabric con --workspace-id o ingesta las tablas faltantes a Bronze/Silver."
        )

    return {
        "product": analysis.product,
        "sabor": analysis.sabor,
        "scenario": scenario,
        "recommendation": recommendation,
        "total_report_views": len(analysis.report_views),
        "total_base_views": len(analysis.base_views),
        "level1_ready_in_silver": l1_ready,
        "level1_total": len(level1_objects),
        "level2_ready_in_silver": l2_ready,
        "level2_total": len(level2_base_tables),
        "local_bronze_count": len(local_scan["bronze_tables"]),
        "local_silver_count": len(local_scan["silver_tables"]),
        "local_scanned_dirs": local_scan["scanned_dirs"],
        "live_fabric_checked": live_scan is not None,
        "live_fabric_summary": {
            "workspace_id": live_scan["workspace_id"],
            "lakehouses": live_scan["lakehouses"],
            "warehouses": live_scan["warehouses"],
        } if live_scan else None,
        "objects": level1_objects,
        "silver_status_map": silver_status_map,
    }


def render_validation_markdown(report: Dict[str, Any]) -> str:
    lines = [
        f"# Validación Pre-Gold (Bronze & Silver) — `{report['product']}`",
        "",
        f"- **Fecha:** `{date.today().isoformat()}`",
        f"- **Sabor detectado:** `{report['sabor']}`",
        f"- **Diagnóstico:** `{report['scenario']}`",
        f"- **Report Views (`rv_*`):** {report['total_report_views']}",
        f"- **Base Views (`bv_*` / 1er Salto):** {report['level1_ready_in_silver']}/{report['level1_total']} listas en Silver",
        f"- **Tablas Base Synapse (Nivel 2):** {report['level2_ready_in_silver']}/{report['level2_total']} listas en Silver",
        f"- **Validación Fabric en vivo:** `{'Sí' if report['live_fabric_checked'] else 'No (solo local)'}`",
        "",
        f"> **Recomendación:** {report['recommendation']}",
        "",
        "## Detalle por Objeto Requerido (1er Salto + Tablas Base)",
        "| # | Base View (`bv_*`) | Objeto Synapse (1er Salto) | Bronze | Silver | Tablas Base Synapse (`fuentes_synapse`) | Estado |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, obj in enumerate(report["objects"], start=1):
        brz = "Sí" if obj["in_bronze"] else "No"
        slv = "Sí" if obj["in_silver"] else "No"
        bases = ", ".join(obj["base_tables_synapse"]) if obj["base_tables_synapse"] else "—"
        lines.append(
            f"| {i} | `{obj['base_view']}` | `{obj['synapse_object']}` | {brz} | {slv} | {bases} | {obj['status']} |"
        )

    if report["local_scanned_dirs"]:
        lines.extend([
            "",
            "## Carpetas Locales Escaneadas",
            f"- Directorios en `output_artefactos/`: {', '.join(f'`{d}`' for d in report['local_scanned_dirs'])}",
            f"- Tablas Bronze locales detectadas: {report['local_bronze_count']}",
            f"- Tablas Silver locales detectadas: {report['local_silver_count']}",
        ])

    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Valida preparación de Bronze y Silver antes de migrar un producto a Gold.")
    parser.add_argument("--producto", "-p", required=True, help="Nombre del producto (ej. DM_PD5)")
    parser.add_argument("--vql-dir", required=True, help="Carpeta con archivos .vql exportados localmente")
    parser.add_argument("--subdominio", "-s", default=None, help="Slug de subdominio local en output_artefactos/ (opcional)")
    parser.add_argument("--workspace-id", "-w", default=None, help="GUID del Workspace Fabric para validación en vivo (solo lectura)")
    parser.add_argument("--output-report", "-o", default=None, help="Ruta destino para guardar el reporte Markdown")
    args = parser.parse_args()

    analysis = parse_vql_directory(args.vql_dir, product=args.producto)
    syn_lineage = load_synapse_lineage_for_product(str(PROJECT_ROOT), args.producto)
    local_scan = scan_local_bronze_silver(PROJECT_ROOT, subdomain_slug=args.subdominio)

    live_scan = None
    if args.workspace_id:
        print(f"[*] Consultando Fabric en modo solo lectura (Workspace: {args.workspace_id})...")
        live_scan = scan_live_fabric_workspace(args.workspace_id)

    report = evaluate_readiness(analysis, syn_lineage, local_scan, live_scan)
    md = render_validation_markdown(report)

    print(f"Producto: {report['product']} | {report['sabor']}")
    print(f"Escenario: {report['scenario']}")
    print(f"Nivel 1 (1er Salto en Silver): {report['level1_ready_in_silver']}/{report['level1_total']}")
    print(f"Nivel 2 (Tablas Base en Silver): {report['level2_ready_in_silver']}/{report['level2_total']}")
    print(f"Recomendación: {report['recommendation']}")

    if args.output_report:
        out_p = Path(args.output_report)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(md, encoding="utf-8")
        json_p = out_p.with_suffix(".json")
        json_p.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[✓] Reporte guardado en: {out_p} y {json_p}")


if __name__ == "__main__":
    main()
