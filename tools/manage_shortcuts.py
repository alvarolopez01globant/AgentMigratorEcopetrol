#!/usr/bin/env python
"""Tool CLI: Lista o crea Shortcuts de OneLake dentro de un Lakehouse en Microsoft Fabric."""
from __future__ import annotations

import argparse
import json
import sys
import requests

if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")


def get_token() -> str:
    try:
        from fabric_cli.core.fab_auth import FabAuth
        return FabAuth().get_access_token(["https://api.fabric.microsoft.com/.default"])
    except Exception:
        from azure.identity import DefaultAzureCredential
        return DefaultAzureCredential().get_token("https://api.fabric.microsoft.com/.default").token


def main() -> None:
    parser = argparse.ArgumentParser(description="Gestiona Shortcuts OneLake en un Lakehouse Fabric.")
    parser.add_argument("--workspace-id", required=True, help="GUID del Workspace destino")
    parser.add_argument("--lakehouse-id", required=True, help="GUID del Lakehouse destino")
    parser.add_argument("--list", action="store_true", help="Listar Shortcuts existentes")
    parser.add_argument("--name", type=str, help="Nombre del Shortcut a crear")
    parser.add_argument("--path", type=str, default="Tables/dbo", help="Ruta destino del Shortcut (ej. Tables/dbo)")
    parser.add_argument("--target-workspace-id", type=str, help="GUID Workspace origen")
    parser.add_argument("--target-lakehouse-id", type=str, help="GUID Lakehouse origen")
    parser.add_argument("--target-path", type=str, help="Ruta origen en OneLake")
    args = parser.parse_args()

    headers = {"Authorization": f"Bearer {get_token()}", "Content-Type": "application/json"}
    base = f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}/items/{args.lakehouse_id}/shortcuts"

    if args.list:
        r = requests.get(base, headers=headers, timeout=60)
        r.raise_for_status()
        for sc in r.json().get("value", []):
            print(f"  - {sc.get('path')}/{sc.get('name')}")
        return

    if not all([args.name, args.target_workspace_id, args.target_lakehouse_id, args.target_path]):
        parser.print_help()
        return

    payload = {
        "path": args.path,
        "name": args.name,
        "target": {
            "oneLake": {
                "workspaceId": args.target_workspace_id,
                "itemId": args.target_lakehouse_id,
                "path": args.target_path,
            }
        },
    }
    r = requests.post(base, headers=headers, json=payload, timeout=60)
    print(f"HTTP {r.status_code}: {json.dumps(r.json(), ensure_ascii=False) if r.text else 'OK'}")


if __name__ == "__main__":
    main()
