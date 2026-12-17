#!/usr/bin/env python
"""Tool CLI: Escanea e inyecta automáticamente descripciones normativas en un Workspace de Microsoft Fabric."""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import requests
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")


def get_fabric_token() -> str:
    try:
        from fabric_cli.core.fab_auth import FabAuth
        return FabAuth().get_access_token(["https://api.fabric.microsoft.com/.default"])
    except Exception:
        from azure.identity import DefaultAzureCredential
        return DefaultAzureCredential().get_token("https://api.fabric.microsoft.com/.default").token


def build_item_description(it: dict) -> str:
    name = it.get("displayName", "")
    t = it.get("type", "")
    clean = re.sub(r"^(lh_|pl_|nb_|env_|vw_|tb_|dim_|th_)", "", name).replace("_", " ").strip().title()
    if t == "Lakehouse":
        if "brz" in name.lower():
            return f"Lakehouse de capa Bronze para {clean}. Almacena archivos raw y tablas de aterrizaje en formato Parquet."
        if "slv" in name.lower():
            return f"Lakehouse de capa Silver para {clean}. Contiene tablas Delta saneadas, tipadas y gobernadas."
        if "gld" in name.lower():
            return f"Lakehouse de capa Gold para {clean}. Almacena modelos dimensionales para consumo analítico."
    if t == "DataPipeline":
        if any(k in name.lower() for k in ("trf", "clean")):
            return f"Pipeline de transformación y carga desde Bronze hacia Silver en Delta Lake para {clean}."
        return f"Pipeline de integración y orquestación de datos en Microsoft Fabric para {clean}."
    if t == "Notebook":
        if "ddl" in name.lower():
            return f"Notebook para la creación y gestión de estructuras DDL y esquemas Delta para {clean}."
        if any(k in name.lower() for k in ("trf", "clean")):
            return f"Notebook de saneamiento, deduplicación y tipado PySpark para {clean}."
        return f"Notebook de procesamiento Apache Spark para {clean}."
    return f"Artefacto {t} para procesamiento y gobierno de datos en {clean}."


def build_activity_description(act: dict) -> str:
    name = act.get("name", "")
    t = act.get("type", "")
    clean = re.sub(r"^(FE_|CD_|LK_|FL_|SV_|SW_|NB_|GM_|WT_|WA_|EP_|SC_|IF_)", "", name).replace("_", " ").strip().title()
    return f"Actividad {t} que ejecuta la operación de flujo de datos para {clean}."


def process_activities(activities: list, stats: dict) -> bool:
    modified = False
    for act in activities:
        if not (act.get("description") or "").strip():
            act["description"] = build_activity_description(act)
            stats["activities_missing"] += 1
            modified = True
        props = act.get("typeProperties") or {}
        for k in ("activities", "ifTrueActivities", "ifFalseActivities", "defaultActivities"):
            if isinstance(props.get(k), list) and process_activities(props[k], stats):
                modified = True
        for c in props.get("cases") or []:
            if isinstance(c.get("activities"), list) and process_activities(c["activities"], stats):
                modified = True
    return modified


def main() -> None:
    parser = argparse.ArgumentParser(description="Audita o completa descripciones Purview/Fabric en un Workspace.")
    parser.add_argument("--workspace-id", required=True, help="GUID del Workspace de Microsoft Fabric")
    parser.add_argument("--dry-run", action="store_true", help="Solo reportar faltantes sin aplicar PATCH")
    args = parser.parse_args()

    token = get_fabric_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    r = requests.get(f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}/items", headers=headers, timeout=60)
    r.raise_for_status()
    items = r.json().get("value", [])
    stats = {"items_missing": 0, "items_updated": 0, "activities_missing": 0, "pipelines_updated": 0}

    for it in items:
        if not (it.get("description") or "").strip():
            stats["items_missing"] += 1
            new_desc = build_item_description(it)
            if args.dry_run:
                print(f"[DRY-RUN] [{it['type']}] {it['displayName']} -> {new_desc}")
            else:
                p = requests.patch(
                    f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}/items/{it['id']}",
                    headers=headers, json={"description": new_desc}, timeout=60
                )
                if p.status_code == 200:
                    stats["items_updated"] += 1
                    print(f"[OK] [{it['type']}] {it['displayName']}")

        if it.get("type") == "DataPipeline":
            g = requests.post(
                f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}/items/{it['id']}/getDefinition",
                headers=headers, timeout=60
            )
            if g.status_code != 200:
                continue
            parts = g.json().get("definition", {}).get("parts", [])
            pipe_mod = False
            new_parts = []
            for part in parts:
                if "pipeline-content" in part.get("path", ""):
                    content = json.loads(base64.b64decode(part["payload"]).decode("utf-8"))
                    if process_activities(content.get("properties", {}).get("activities", []), stats):
                        pipe_mod = True
                        new_parts.append({
                            "path": part["path"],
                            "payload": base64.b64encode(json.dumps(content, ensure_ascii=False).encode("utf-8")).decode("utf-8"),
                            "payloadType": part.get("payloadType", "InlineBase64"),
                        })
                        continue
                new_parts.append(part)
            if pipe_mod and not args.dry_run:
                u = requests.post(
                    f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}/items/{it['id']}/updateDefinition",
                    headers=headers, json={"definition": {"parts": new_parts}}, timeout=60
                )
                if u.status_code in (200, 202):
                    stats["pipelines_updated"] += 1

    print(f"Resumen: {json.dumps(stats, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
