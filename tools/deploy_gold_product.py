#!/usr/bin/env python
"""
Tool CLI: Despliega la capa Gold de un producto en su Workspace Gold de Microsoft Fabric:
  1. Carpetas estándar (Lakehouse, Warehouse, Notebooks, Pipelines)
  2. Lakehouse Gold (enableSchemas=True) y Warehouse Gold
  3. OneLake Shortcuts desde el Lakehouse Silver hacia el Lakehouse Gold (cero duplicación)
  4. Notebooks PySpark Gold con inyección dinámica de default_lakehouse
  5. Pipeline orquestador Fabric Gold con GUIDs reales de los Notebooks desplegados

Nota de gobernanza: No ejecuta DDL T-SQL (CREATE VIEW) en el Warehouse; los scripts ddl/*.sql
permanecen bajo compuerta humana.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

import requests
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
load_dotenv(PROJECT_ROOT / ".env", override=False)

if sys.stdout.encoding != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

from src.workspace_deployer import WorkspaceDeployer


def get_or_create_warehouse(deployer: WorkspaceDeployer, display_name: str, target_folder_id: Optional[str] = None) -> str:
    items_url = f"https://api.fabric.microsoft.com/v1/workspaces/{deployer.workspace_id}/items"
    res_items = requests.get(items_url, headers=deployer.fabric_headers, timeout=60)
    res_items.raise_for_status()
    for it in res_items.json().get("value", []):
        if it.get("displayName") == display_name and it.get("type") == "Warehouse":
            wh_id = it["id"]
            if target_folder_id and it.get("folderId") != target_folder_id:
                deployer.move_item(wh_id, target_folder_id)
            return wh_id

    wh_url = f"https://api.fabric.microsoft.com/v1/workspaces/{deployer.workspace_id}/warehouses"
    r = requests.post(wh_url, headers=deployer.fabric_headers, json={"displayName": display_name}, timeout=60)
    if r.status_code in (200, 201, 202):
        wh_id = (r.json() or {}).get("id") if r.content and r.text.strip() != "null" else None
        for _ in range(12):
            if wh_id:
                break
            time.sleep(3)
            chk = requests.get(items_url, headers=deployer.fabric_headers, timeout=60).json().get("value", [])
            for it in chk:
                if it.get("displayName") == display_name and it.get("type") == "Warehouse":
                    wh_id = it["id"]
                    break
        if wh_id and target_folder_id:
            deployer.move_item(wh_id, target_folder_id)
        if wh_id:
            return wh_id
    raise RuntimeError(f"Error creando Warehouse {display_name}: HTTP {r.status_code} {r.text[:300]}")


def create_onelake_shortcuts(
    deployer: WorkspaceDeployer,
    gold_lh_id: str,
    silver_ws_id: str,
    silver_lh_id: str,
    tables: List[str],
    schema: str = "dbo",
) -> Dict[str, int]:
    base = f"https://api.fabric.microsoft.com/v1/workspaces/{deployer.workspace_id}/items/{gold_lh_id}/shortcuts"
    existing_r = requests.get(base, headers=deployer.fabric_headers, timeout=60)
    existing = set()
    if existing_r.status_code == 200:
        existing = {sc.get("name", "").lower() for sc in existing_r.json().get("value", [])}

    created = skipped = failed = 0
    for tbl in tables:
        if tbl.lower() in existing:
            skipped += 1
            continue
        payload = {
            "path": f"Tables/{schema}",
            "name": tbl,
            "target": {
                "oneLake": {
                    "workspaceId": silver_ws_id,
                    "itemId": silver_lh_id,
                    "path": f"Tables/{schema}/{tbl}",
                }
            },
        }
        r = requests.post(base, headers=deployer.fabric_headers, json=payload, timeout=60)
        if r.status_code in (200, 201):
            created += 1
        elif r.status_code == 409:
            skipped += 1
        else:
            failed += 1
            print(f"  [!] Shortcut {tbl} fallo: HTTP {r.status_code} {r.text[:180]}")
    return {"created": created, "skipped": skipped, "failed": failed}


def deploy_single_ipynb(
    deployer: WorkspaceDeployer,
    ipynb_file: Path,
    gold_lh_id: str,
    gold_lh_name: str,
    target_folder_id: Optional[str] = None,
) -> str:
    nb_name = ipynb_file.stem
    nb_json = json.loads(ipynb_file.read_text(encoding="utf-8"))
    nb_json.setdefault("metadata", {})["dependencies"] = {
        "lakehouse": {
            "known_lakehouses": [{"id": gold_lh_id}],
            "default_lakehouse": gold_lh_id,
            "default_lakehouse_name": gold_lh_name,
            "default_lakehouse_workspace_id": deployer.workspace_id,
        }
    }
    raw_bytes = json.dumps(nb_json, indent=2, ensure_ascii=False).encode("utf-8")
    parts = [{
        "path": "notebook-content.ipynb",
        "payload": base64.b64encode(raw_bytes).decode("utf-8"),
        "payloadType": "InlineBase64",
    }]

    items_url = f"https://api.fabric.microsoft.com/v1/workspaces/{deployer.workspace_id}/items"
    existing_items = requests.get(items_url, headers=deployer.fabric_headers, timeout=60).json().get("value", [])
    existing_id = next((it["id"] for it in existing_items if it.get("displayName") == nb_name and it.get("type") == "Notebook"), None)

    if existing_id:
        upd_url = f"{items_url}/{existing_id}/updateDefinition"
        r = requests.post(upd_url, headers=deployer.fabric_headers, json={"definition": {"format": "ipynb", "parts": parts}}, timeout=60)
        if r.status_code not in (200, 201, 202):
            raise RuntimeError(f"Error actualizando notebook {nb_name}: HTTP {r.status_code} {r.text[:200]}")
        if target_folder_id:
            deployer.move_item(existing_id, target_folder_id)
        return existing_id

    payload = {"displayName": nb_name, "type": "Notebook", "definition": {"format": "ipynb", "parts": parts}}
    r = requests.post(items_url, headers=deployer.fabric_headers, json=payload, timeout=60)
    if r.status_code in (200, 201, 202):
        nb_id = (r.json() or {}).get("id") if r.content and r.text.strip() != "null" else None
        for _ in range(10):
            if nb_id:
                break
            time.sleep(2)
            for it in requests.get(items_url, headers=deployer.fabric_headers, timeout=60).json().get("value", []):
                if it.get("displayName") == nb_name and it.get("type") == "Notebook":
                    nb_id = it["id"]
                    break
        if nb_id and target_folder_id:
            deployer.move_item(nb_id, target_folder_id)
        if nb_id:
            return nb_id
    raise RuntimeError(f"Error creando notebook {nb_name}: HTTP {r.status_code} {r.text[:250]}")


def deploy_gold_pipeline(
    deployer: WorkspaceDeployer,
    pipeline_spec_path: Path,
    notebook_id_map: Dict[str, str],
    target_folder_id: Optional[str] = None,
) -> str:
    spec = json.loads(pipeline_spec_path.read_text(encoding="utf-8"))
    pl_name = spec["name"]
    activities = []
    for act in spec["properties"]["activities"]:
        nb_name = act["typeProperties"]["notebook"]
        nb_id = notebook_id_map.get(nb_name)
        if not nb_id:
            continue
        activities.append({
            "name": act["name"],
            "type": "TridentNotebook",
            "description": act.get("description", ""),
            "dependsOn": act.get("dependsOn", []),
            "policy": {"timeout": "0.12:00:00", "retry": 0, "retryIntervalInSeconds": 30},
            "typeProperties": {
                "notebookId": nb_id,
                "workspaceId": deployer.workspace_id,
            },
        })

    pl_content = {
        "properties": {
            "description": spec["properties"].get("description", ""),
            "activities": activities,
        }
    }
    raw_bytes = json.dumps(pl_content, indent=2, ensure_ascii=False).encode("utf-8")
    parts = [{
        "path": "pipeline-content.json",
        "payload": base64.b64encode(raw_bytes).decode("utf-8"),
        "payloadType": "InlineBase64",
    }]

    items_url = f"https://api.fabric.microsoft.com/v1/workspaces/{deployer.workspace_id}/items"
    existing_items = requests.get(items_url, headers=deployer.fabric_headers, timeout=60).json().get("value", [])
    existing_id = next((it["id"] for it in existing_items if it.get("displayName") == pl_name and it.get("type") == "DataPipeline"), None)

    if existing_id:
        upd_url = f"{items_url}/{existing_id}/updateDefinition"
        r = requests.post(upd_url, headers=deployer.fabric_headers, json={"definition": {"parts": parts}}, timeout=60)
        if r.status_code not in (200, 201, 202):
            raise RuntimeError(f"Error actualizando pipeline {pl_name}: HTTP {r.status_code} {r.text[:200]}")
        if target_folder_id:
            deployer.move_item(existing_id, target_folder_id)
        return existing_id

    payload = {"displayName": pl_name, "type": "DataPipeline", "definition": {"parts": parts}}
    r = requests.post(items_url, headers=deployer.fabric_headers, json=payload, timeout=60)
    if r.status_code in (200, 201, 202):
        pl_id = (r.json() or {}).get("id") if r.content and r.text.strip() != "null" else None
        for _ in range(10):
            if pl_id:
                break
            time.sleep(2)
            for it in requests.get(items_url, headers=deployer.fabric_headers, timeout=60).json().get("value", []):
                if it.get("displayName") == pl_name and it.get("type") == "DataPipeline":
                    pl_id = it["id"]
                    break
        if pl_id and target_folder_id:
            deployer.move_item(pl_id, target_folder_id)
        if pl_id:
            return pl_id
    raise RuntimeError(f"Error creando pipeline {pl_name}: HTTP {r.status_code} {r.text[:250]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Despliega capa Gold (Lakehouse, Warehouse, Shortcuts, Notebooks y Pipeline).")
    parser.add_argument("--gold-workspace-id", required=True)
    parser.add_argument("--silver-workspace-id", required=True)
    parser.add_argument("--silver-lakehouse-id", required=True)
    parser.add_argument("--product", default="DM_PD5")
    parser.add_argument("--gold-lakehouse-name", default="lh_gld_dm_pd5")
    parser.add_argument("--gold-warehouse-name", default="wh_gld_dm_pd5")
    parser.add_argument("--gold-dir", default="output_artefactos/dm_pd5/gold")
    parser.add_argument("--tables", required=True, help="Lista separada por coma de tablas Silver para Shortcuts")
    args = parser.parse_args()

    deployer = WorkspaceDeployer(args.gold_workspace_id)
    deployer.get_existing_folders()

    # 1. Carpetas Gold
    f_gld = deployer.get_or_create_folder("Gold")
    f_lh = deployer.get_or_create_folder("Lakehouse", parent_folder_id=f_gld)
    f_wh = deployer.get_or_create_folder("Warehouse", parent_folder_id=f_gld)
    f_nb = deployer.get_or_create_folder("Notebooks", parent_folder_id=f_gld)
    f_pl = deployer.get_or_create_folder("Pipelines", parent_folder_id=f_gld)
    print(f"[OK] Carpetas Gold listas en Workspace {args.gold_workspace_id}")

    # 2. Lakehouse + Warehouse
    lh_id = deployer.create_lakehouse(args.gold_lakehouse_name, target_folder_id=f_lh)
    print(f"[OK] Lakehouse Gold: {args.gold_lakehouse_name} ({lh_id})")
    wh_id = get_or_create_warehouse(deployer, args.gold_warehouse_name, target_folder_id=f_wh)
    print(f"[OK] Warehouse Gold: {args.gold_warehouse_name} ({wh_id})")

    # 3. OneLake Shortcuts
    tables = [t.strip() for t in args.tables.split(",") if t.strip()]
    sc_res = create_onelake_shortcuts(deployer, lh_id, args.silver_workspace_id, args.silver_lakehouse_id, tables)
    print(f"[OK] OneLake Shortcuts ({len(tables)}): creados={sc_res['created']}, ya_existian={sc_res['skipped']}, fallidos={sc_res['failed']}")

    # 4. Notebooks PySpark
    gold_path = Path(args.gold_dir)
    nb_files = sorted((gold_path / "notebooks").glob("*.ipynb"))
    nb_map: Dict[str, str] = {}
    for nb_f in nb_files:
        nb_id = deploy_single_ipynb(deployer, nb_f, lh_id, args.gold_lakehouse_name, target_folder_id=f_nb)
        nb_map[nb_f.stem] = nb_id
    print(f"[OK] Notebooks PySpark desplegados: {len(nb_map)}/{len(nb_files)}")

    # 5. Pipeline Orquestador Gold
    pipe_file = next(gold_path.glob("pl_trf_gold_*.json"), None)
    if pipe_file:
        pl_id = deploy_gold_pipeline(deployer, pipe_file, nb_map, target_folder_id=f_pl)
        print(f"[OK] Pipeline Gold desplegado: {pipe_file.stem} ({pl_id})")

    summary = {
        "gold_workspace_id": args.gold_workspace_id,
        "lakehouse_id": lh_id,
        "warehouse_id": wh_id,
        "shortcuts": sc_res,
        "notebooks_deployed": len(nb_map),
        "notebook_ids": nb_map,
    }
    (gold_path / "deploy_gold_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("[✓] Despliegue Gold completado.")


if __name__ == "__main__":
    main()
