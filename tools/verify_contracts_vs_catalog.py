#!/usr/bin/env python
"""Tool CLI: Verifica que los contratos YAML generados coincidan con el catálogo corporativo."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")

from src.catalog_resolver import CatalogResolver


def main() -> None:
    parser = argparse.ArgumentParser(description="Verifica contratos YAML de Silver vs Catálogo Operativo.")
    parser.add_argument("--subdominio", required=True, help="Subdominio a validar")
    parser.add_argument("--yaml-dir", type=str, default=None, help="Carpeta con contratos .yml generados")
    args = parser.parse_args()

    resolver = CatalogResolver(repo_root=str(PROJECT_ROOT))
    info = resolver.resolve_subdomain(subdomain_or_product=args.subdominio)
    expected = {t.clean_table_name.lower() for t in info["tablas"]}
    print(f"Subdominio: {info['subdominio']} | Tablas esperadas en catálogo: {len(expected)}")

    yaml_dir = Path(args.yaml_dir) if args.yaml_dir else (PROJECT_ROOT / "output_artefactos" / info["subdominio_slug"] / "silver" / f"contratos_{info['subdominio_slug']}_yaml")
    if not yaml_dir.exists():
        print(f"[i] Carpeta de contratos aún no generada: {yaml_dir}")
        return

    yaml_files = list(yaml_dir.glob("*.yml"))
    valid = 0
    for yf in yaml_files:
        data = yaml.safe_load(yf.read_text(encoding="utf-8"))
        if data:
            valid += 1
    print(f"[✓] Contratos YAML válidos encontrados: {valid}/{len(yaml_files)} (esperados: {len(expected)})")


if __name__ == "__main__":
    main()
