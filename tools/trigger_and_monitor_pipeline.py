#!/usr/bin/env python
"""Tool CLI: Dispara y monitorea en vivo un DataPipeline en Microsoft Fabric."""
from __future__ import annotations

import argparse
import sys
import time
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
    parser = argparse.ArgumentParser(description="Dispara y monitorea un DataPipeline en Microsoft Fabric.")
    parser.add_argument("--workspace-id", required=True, help="GUID del Workspace")
    parser.add_argument("--pipeline-id", required=True, help="GUID del DataPipeline")
    parser.add_argument("--poll-seconds", type=int, default=15, help="Intervalo de monitoreo en segundos")
    parser.add_argument("--no-wait", action="store_true", help="Solo disparar sin esperar finalización")
    args = parser.parse_args()

    headers = {"Authorization": f"Bearer {get_token()}", "Content-Type": "application/json"}
    url = f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}/items/{args.pipeline_id}/jobs/instances?jobType=Pipeline"
    r = requests.post(url, headers=headers, timeout=60)
    if r.status_code not in (200, 202):
        print(f"[!] Error disparando pipeline: {r.status_code} {r.text}")
        sys.exit(1)

    loc = r.headers.get("Location")
    print(f"[✓] Pipeline disparado. Monitor URL: {loc}")
    if args.no_wait or not loc:
        return

    while True:
        time.sleep(args.poll_seconds)
        st = requests.get(loc, headers=headers, timeout=60).json()
        status = st.get("status", "Unknown")
        print(f"  Estado: {status}")
        if status in ("Completed", "Failed", "Cancelled", "Deduped"):
            if status != "Completed":
                print(f"[!] Detalle de error: {st.get('failureReason')}")
                sys.exit(1)
            print("[✓] Pipeline completado exitosamente.")
            break


if __name__ == "__main__":
    main()
