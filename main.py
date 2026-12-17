#!/usr/bin/env python
"""
ecp-migrador-fabric-medallion — CLI Principal
Motor Determinista de Generación y Despliegue de Artefactos Microsoft Fabric (Bronze, Silver y Gold).
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

if sys.stdout.encoding != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

from src.catalog_resolver import CatalogResolver
from src.bronze_generator import BronzeGenerator
from src.silver_generator import SilverGenerator
from src.gold_generator import GoldGenerator
from src.workspace_deployer import WorkspaceDeployer


def main() -> None:
    parser = argparse.ArgumentParser(
        description="ecp-migrador-fabric-medallion | Generador y Desplegador Medallion para Microsoft Fabric",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument("--subdominio", "-s", type=str, default=None, help="Subdominio o Producto a generar")
    parser.add_argument("--conexion", "-c", type=str, default=None, help="Conexión de origen opcional")
    parser.add_argument("--tablas", "-t", type=str, default=None, help="Tablas específicas separadas por coma")
    parser.add_argument("--tables-file", "-f", type=str, default=None, help="Archivo con lista de tablas a migrar")
    parser.add_argument("--solo-no-cargadas", action="store_true", help="Filtrar solo tablas con estado 'No cargada'")
    parser.add_argument("--capa", choices=["all", "bronze", "silver", "gold"], default="all", help="Capa(s) a generar")
    parser.add_argument("--output-dir", "-o", type=str, default=None, help="Directorio de salida")
    parser.add_argument("--dominio", "-d", type=str, default=None, help="Sobrescribir Dominio corporativo")
    parser.add_argument("--list-subdominios", "-l", action="store_true", help="Listar subdominios del catálogo")
    parser.add_argument("--deploy-workspace", "-w", type=str, default=None, help="GUID del Workspace Fabric destino")
    parser.add_argument("--vql-dir", type=str, default=None, help="Carpeta con archivos .vql locales para migración Gold (Sabor 2/4)")
    parser.add_argument("--warehouse-gold", type=str, default="", help="Nombre del Warehouse Gold en Fabric (ej. wh_gld_dm_pd5)")
    parser.add_argument("--lakehouse-silver", type=str, default="", help="Nombre del Lakehouse Silver/Shortcut fuente")
    parser.add_argument("--source-schema", type=str, default="dbo", help="Esquema fuente en el Lakehouse Silver/Shortcut")
    parser.add_argument("--report-schema", type=str, default="", help="Esquema destino de vistas en el Warehouse Gold")
    args = parser.parse_args()

    repo_root = str(PROJECT_ROOT)
    resolver = CatalogResolver(repo_root=repo_root)

    if args.list_subdominios:
        df_cat = resolver._get_catalogo_df()
        print("Subdominios principales en el catálogo:")
        for s_name, count in df_cat["subdominio"].value_counts().head(30).items():
            print(f"  * {s_name:<45} ({count} filas)")
        return

    selected_tables = None
    if args.tables_file:
        selected_tables = resolver.parse_table_selection(args.tables_file)
    elif args.tablas:
        selected_tables = resolver.parse_table_selection(args.tablas)

    if not args.subdominio and not args.conexion and not selected_tables and not args.vql_dir:
        parser.print_help()
        sys.exit(1)

    t0 = time.time()

    # Flujo dedicado Gold desde VQL local (Sabor 2 / Sabor 4 con validación Bronze/Silver)
    if args.vql_dir and args.capa == "gold":
        from src.utils import to_snake
        product_name = args.subdominio or Path(args.vql_dir).resolve().name
        prod_slug = to_snake(product_name)
        out_dir = args.output_dir or os.path.join(repo_root, "output_artefactos", prod_slug)
        os.makedirs(out_dir, exist_ok=True)
        print(f"[*] Generando capa GOLD desde VQL para {product_name} -> {out_dir}")
        gld_res = GoldGenerator(repo_root=repo_root).generate_from_vql(
            product=product_name,
            vql_dir=args.vql_dir,
            output_base_dir=out_dir,
            warehouse_gold=args.warehouse_gold,
            lakehouse_silver=args.lakehouse_silver,
            source_schema=args.source_schema,
            report_schema=args.report_schema,
            workspace_id=args.deploy_workspace,
        )
        print(f"  [OK] Sabor          -> {gld_res['sabor']}")
        print(f"  [OK] Validación B/S -> {gld_res['scenario']} ({os.path.basename(gld_res['validation_md'])})")
        print(f"  [OK] Matriz Puente  -> {os.path.basename(gld_res['bridge_matrix_file'])}")
        print(f"  [OK] Shortcuts JSON -> {os.path.basename(gld_res['shortcuts_file'])}")
        print(f"  [OK] Vistas T-SQL   -> {len(gld_res['ddl_files'])} DDLs + {len(gld_res['ledger_files'])} ledgers (compuerta humana)")
        print(f"[✓] Proceso completado en {time.time() - t0:.1f}s.")
        return

    info = resolver.resolve_subdomain(
        subdomain_or_product=args.subdominio,
        connection_name=args.conexion,
        selected_tables=selected_tables,
        only_unloaded=args.solo_no_cargadas,
    )
    if args.dominio:
        info["dominio"] = args.dominio
    if info["total_tablas"] == 0:
        print("[!] No se encontraron tablas para los criterios indicados.")
        sys.exit(1)

    out_dir = args.output_dir or os.path.join(repo_root, "output_artefactos", info["subdominio_slug"])
    os.makedirs(out_dir, exist_ok=True)
    print(f"[*] Generando {info['subdominio']} ({info['total_tablas']} tablas) -> {out_dir}")

    capas = ["bronze", "silver", "gold"] if args.capa == "all" else [args.capa]
    brz_res = slv_res = None

    if "bronze" in capas:
        brz_res = BronzeGenerator(repo_root=repo_root).generate(info, out_dir)
        print(f"  [OK] BRONZE -> {os.path.basename(brz_res['pipeline_dir'])}")
    if "silver" in capas:
        slv_res = SilverGenerator(repo_root=repo_root).generate(info, out_dir)
        print(f"  [OK] SILVER -> {os.path.basename(slv_res['yaml_dir'])} ({info['total_tablas']} contratos YAML)")
    if "gold" in capas:
        gld_res = GoldGenerator(repo_root=repo_root).generate(info, out_dir)
        print(f"  [OK] GOLD   -> {os.path.basename(gld_res['ddl_sql_file'])}")

    ws_id = args.deploy_workspace or os.getenv("FABRIC_WORKSPACE_ID")
    if args.deploy_workspace and ws_id:
        deployer = WorkspaceDeployer(ws_id)
        mod = info.get("product") or info["subdominio_slug"].upper()
        slug = info["subdominio_slug"]
        folders = deployer.setup_ecopetrol_folder_hierarchy(mod)
        lh_brz = deployer.create_lakehouse(f"lh_brz_{slug}", target_folder_id=folders["ingesta_lakehouse"])
        lh_slv = deployer.create_lakehouse(f"lh_slv_{slug}", target_folder_id=folders["preparacion_lakehouse"])
        print(f"  [OK] Lakehouses desplegados: Bronze={lh_brz}, Silver={lh_slv}")

    print(f"[✓] Proceso completado en {time.time() - t0:.1f}s.")


if __name__ == "__main__":
    main()
