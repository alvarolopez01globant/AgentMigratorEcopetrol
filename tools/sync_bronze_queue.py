#!/usr/bin/env python
"""Tool CLI: Lista archivos Parquet en Landing Bronze de OneLake para verificar sincronización."""
from __future__ import annotations

import argparse
import sys
import requests

if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")


def get_onelake_token() -> str:
    try:
        from fabric_cli.core.fab_auth import FabAuth
        return FabAuth().get_access_token(["https://storage.azure.com/.default"])
    except Exception:
        from azure.identity import DefaultAzureCredential
        return DefaultAzureCredential().get_token("https://storage.azure.com/.default").token


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspecciona archivos aterrizados en Landing Bronze OneLake.")
    parser.add_argument("--workspace-name", required=True, help="Nombre del Workspace (ej. WS-FB-DEV-PortafolioPlaneacion-GLB)")
    parser.add_argument("--bronze-lh", required=True, help="Nombre del Lakehouse Bronze (ej. lh_brz_portafolio_planeacion)")
    parser.add_argument("--prefix", default="Files/Ecopetrol", help="Prefijo de carpeta en OneLake")
    args = parser.parse_args()

    url = f"https://onelake.dfs.fabric.microsoft.com/{args.workspace_name}/{args.bronze_lh}.Lakehouse/{args.prefix}?resource=filesystem&recursive=true"
    r = requests.get(url, headers={"Authorization": f"Bearer {get_onelake_token()}"}, timeout=60)
    r.raise_for_status()
    paths = [p for p in r.json().get("paths", []) if not p.get("isDirectory") and p.get("name", "").endswith(".parquet")]
    print(f"Total archivos Parquet encontrados en {args.bronze_lh}/{args.prefix}: {len(paths)}")
    for p in paths[:25]:
        print(f"  - {p['name']} ({p.get('contentLength', 0)} bytes)")


if __name__ == "__main__":
    main()
