#!/usr/bin/env python
"""Tool CLI: Inspecciona o actualiza una celda puntual de un Notebook desplegado en Fabric."""
from __future__ import annotations

import argparse
import base64
import json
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
    parser = argparse.ArgumentParser(description="Inspecciona o parchea una celda de un Notebook en Fabric.")
    parser.add_argument("--workspace-id", required=True)
    parser.add_argument("--notebook-id", required=True)
    parser.add_argument("--cell-index", type=int, default=None, help="Índice 0-based de la celda a inspeccionar/reemplazar")
    parser.add_argument("--code-file", type=str, default=None, help="Archivo .py con el nuevo código para la celda")
    args = parser.parse_args()

    headers = {"Authorization": f"Bearer {get_token()}", "Content-Type": "application/json"}
    g = requests.post(
        f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}/items/{args.notebook_id}/getDefinition?format=ipynb",
        headers=headers, timeout=60
    )
    g.raise_for_status()
    parts = g.json().get("definition", {}).get("parts", [])
    nb_part = next((p for p in parts if p["path"].endswith(".ipynb")), None)
    if not nb_part:
        print("[!] No se encontró definición .ipynb en el notebook.")
        return

    nb_json = json.loads(base64.b64decode(nb_part["payload"]).decode("utf-8"))
    cells = nb_json.get("cells", [])
    print(f"Total celdas en notebook: {len(cells)}")

    if args.cell_index is None:
        for i, c in enumerate(cells):
            first_line = ("".join(c.get("source", [])).splitlines() or [""])[0][:80]
            print(f"  [{i:02d}] ({c.get('cell_type')}) {first_line}")
        return

    if args.code_file is None:
        print("".join(cells[args.cell_index].get("source", [])))
        return

    new_lines = Path(args.code_file).read_text(encoding="utf-8").splitlines(keepends=True)
    cells[args.cell_index]["source"] = new_lines
    nb_part["payload"] = base64.b64encode(json.dumps(nb_json, ensure_ascii=False).encode("utf-8")).decode("utf-8")
    u = requests.post(
        f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}/items/{args.notebook_id}/updateDefinition",
        headers=headers, json={"definition": {"parts": parts}}, timeout=60
    )
    print(f"Update celda {args.cell_index}: HTTP {u.status_code}")


if __name__ == "__main__":
    main()
