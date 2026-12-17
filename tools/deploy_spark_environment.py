#!/usr/bin/env python
"""Tool CLI: Sube librerías corporativas (.whl) a un Environment de Microsoft Fabric."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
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
    parser = argparse.ArgumentParser(description="Publica un paquete .whl en un Fabric Environment.")
    parser.add_argument("--workspace-id", required=True)
    parser.add_argument("--environment-id", required=True)
    parser.add_argument("--wheel", required=True, help="Ruta local al archivo .whl")
    parser.add_argument("--publish", action="store_true", help="Publicar cambios del Environment al finalizar")
    args = parser.parse_args()

    whl_path = Path(args.wheel)
    if not whl_path.exists():
        print(f"[!] No existe el archivo: {whl_path}")
        sys.exit(1)

    headers = {"Authorization": f"Bearer {get_token()}"}
    up_url = f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}/environments/{args.environment_id}/staging/libraries"
    with open(whl_path, "rb") as fh:
        r = requests.post(up_url, headers=headers, files={"file": (whl_path.name, fh, "application/octet-stream")}, timeout=120)
    print(f"Upload {whl_path.name}: HTTP {r.status_code}")

    if args.publish and r.status_code in (200, 201, 202):
        pub_url = f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}/environments/{args.environment_id}/staging/publish"
        rp = requests.post(pub_url, headers=headers, timeout=60)
        print(f"Publish Environment: HTTP {rp.status_code}")


if __name__ == "__main__":
    main()
