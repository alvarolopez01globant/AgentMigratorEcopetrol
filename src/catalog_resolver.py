"""
Catalog Resolver:
Extrae y unifica metadatos 100% de forma dinámica desde:
1. Catálogo Operativo Ecopetrol (01_Catalogo_Operativo en Excel)
2. Catálogo Maestro (catalogo_operativo_master.parquet)
3. Catálogo Físico de Columnas y Conexiones (ecp_columns parquet)
4. Inventario de Fuentes Synapse (Fuentes orígenes synapse)

Permite resolver:
- Todo un subdominio o producto (--subdominio)
- Una conexión específica (--conexion)
- Un subconjunto exacto de tablas seleccionadas por el usuario (--tablas o --tables-file)
  extrayendo automáticamente para cada tabla su fuente, esquema, conexión, ruta landing y columnas.
"""
import os
import re
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any
import pandas as pd
from .utils import to_snake, fix_collision, map_spark_type, map_tsql_type


@dataclass
class ColumnMetadata:
    original_name: str
    clean_name: str
    spark_type: str
    tsql_type: str
    is_collision: bool
    ordinal_position: int = 0


@dataclass
class TableMetadata:
    table_name: str
    clean_table_name: str
    source_system: str
    source_schema: str
    technology: str
    classification: str  # 'CURATED' or 'COMPATIBILITY'
    domain: str
    subdomain: str
    product: str
    columns: List[ColumnMetadata] = field(default_factory=list)
    synapse_details: Dict[str, Any] = field(default_factory=dict)
    connection_name: Optional[str] = None
    landing_path: Optional[str] = None
    load_type: str = "FullLoad"
    copy_enabled: bool = True


class CatalogResolver:
    def __init__(self, repo_root: Optional[str] = None):
        self.repo_root = repo_root or self._find_repo_root()
        self.cache_dir = os.path.join(self.repo_root, ".cache", "catalog_cache")
        os.makedirs(self.cache_dir, exist_ok=True)

        self.excel_path = os.path.join(self.repo_root, "catalogo", "Catalogo_Operativo_ECP_v1_1.xlsm")
        self.master_parquet_path = os.path.join(self.repo_root, "catalogo", "catalogo_operativo_master.parquet")
        self.ecp_tables_path = os.path.join(self.repo_root, "catalogo", "data_tables", "data_tables", "ecp_tables")
        self.ecp_columns_path = os.path.join(self.repo_root, "catalogo", "data_tables", "data_tables", "ecp_columns")

        self._df_catalogo: Optional[pd.DataFrame] = None
        self._df_synapse: Optional[pd.DataFrame] = None
        self._df_columns: Optional[pd.DataFrame] = None
        self._df_master: Optional[pd.DataFrame] = None

    def _find_repo_root(self) -> str:
        current = os.path.abspath(os.path.dirname(__file__))
        while current and os.path.basename(current):
            if os.path.exists(os.path.join(current, "catalogo")):
                return current
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
        return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

    def _get_catalogo_df(self) -> pd.DataFrame:
        if self._df_catalogo is not None:
            return self._df_catalogo

        cache_file = os.path.join(self.cache_dir, "01_catalogo_operativo.parquet")
        if os.path.exists(cache_file):
            try:
                self._df_catalogo = pd.read_parquet(cache_file)
                return self._df_catalogo
            except Exception:
                pass

        df = pd.read_excel(self.excel_path, sheet_name="01_Catalogo_Operativo")
        col_rename = {c: to_snake(str(c)) for c in df.columns}
        df = df.rename(columns=col_rename)
        # Convertir columnas object a string para evitar errores de serialización en Parquet
        for col_name in df.columns:
            if df[col_name].dtype == "object":
                df[col_name] = df[col_name].where(df[col_name].notna(), None).astype(str).replace({"None": None, "nan": None})

        try:
            df.to_parquet(cache_file, index=False)
        except Exception:
            pass

        self._df_catalogo = df
        return self._df_catalogo

    def _get_synapse_df(self) -> pd.DataFrame:
        if self._df_synapse is not None:
            return self._df_synapse

        cache_file = os.path.join(self.cache_dir, "fuentes_synapse.parquet")
        if os.path.exists(cache_file):
            try:
                self._df_synapse = pd.read_parquet(cache_file)
                return self._df_synapse
            except Exception:
                pass

        df = pd.read_excel(self.excel_path, sheet_name="Fuentes orígenes synapse")
        col_rename = {c: to_snake(str(c)) for c in df.columns}
        df = df.rename(columns=col_rename)
        alias_cols = {
            "tabla_synapse": "tabla",
            "data_factory": "factory",
            "pipeline_carga": "pipeline",
            "actividad_adf": "actividad",
            "sistema_fuente": "tipo_fuente",
            "servidor_synapse": "servidor_fuente",
        }
        for src_col, dst_col in alias_cols.items():
            if src_col in df.columns and dst_col not in df.columns:
                df[dst_col] = df[src_col]
        for col_name in df.columns:
            if df[col_name].dtype == "object":
                df[col_name] = df[col_name].where(df[col_name].notna(), None).astype(str).replace({"None": None, "nan": None})

        try:
            df.to_parquet(cache_file, index=False)
        except Exception:
            pass

        self._df_synapse = df
        return self._df_synapse

    def _get_columns_df(self) -> pd.DataFrame:
        if self._df_columns is None:
            self._df_columns = pd.read_parquet(self.ecp_columns_path)
        return self._df_columns

    def _get_master_df(self) -> pd.DataFrame:
        if self._df_master is None and os.path.exists(self.master_parquet_path):
            self._df_master = pd.read_parquet(self.master_parquet_path)
        return self._df_master

    @staticmethod
    def _homologate_dev_connection(conn_name: Optional[str]) -> Optional[str]:
        """Homologa conexiones de QA/PRD a su equivalente DEV cuando aplica."""
        if not conn_name or str(conn_name) in ("None", "nan", ""):
            return None
        c = str(conn_name).strip()
        if c == "cnx_syn_qa_dsaeuecpqasbigdatafab":
            return "cnx_syn_dev_dsaeuecpdevbigdatafab"
        return c

    @staticmethod
    def parse_table_selection(raw_input: str) -> List[str]:
        """
        Extrae nombres de tablas desde una lista separada por comas, saltos de línea,
        o incluso texto/tablas Markdown o TSV copiadas por el usuario.
        """
        if os.path.exists(raw_input):
            with open(raw_input, "r", encoding="utf-8") as f:
                text = f.read()
        else:
            text = raw_input

        candidates = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            # Si es una fila TSV o Markdown con varias columnas (ej. "1\tDIM_BUCKET...\tDimensión...")
            parts = re.split(r"[\t|,;]+", line)
            parts = [p.strip() for p in parts if p.strip()]
            if not parts:
                continue
            # Si el primer token es un número de fila (#), tomar el segundo token
            if len(parts) >= 2 and parts[0].isdigit():
                tok = parts[1]
                if re.match(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ_][A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ_]*$", tok):
                    candidates.append(tok)
                    continue
            # Si son nombres separados por coma/espacio en una línea simple
            for p in parts:
                if re.match(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ_][A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ_]*$", p) and p.upper() not in ("TABLA", "TIPO", "DIMENSION", "HECHO", "STAGING"):
                    candidates.append(p)

        # Deduplicar preservando el orden
        seen = set()
        result = []
        for c in candidates:
            if c.upper() not in seen:
                seen.add(c.upper())
                result.append(c)
        return result

    def resolve_subdomain(
        self,
        subdomain_or_product: Optional[str] = None,
        connection_name: Optional[str] = None,
        selected_tables: Optional[List[str]] = None,
        only_unloaded: bool = False
    ) -> Dict[str, Any]:
        """
        Resuelve dinámicamente todas las tablas, columnas, esquemas, conexiones y rutas landing
        a partir de los catálogos corporativos sin quemar ningún valor.
        """
        df_cat = self._get_catalogo_df()
        df_syn = self._get_synapse_df()
        df_cols = self._get_columns_df()
        df_master = self._get_master_df()

        matched_cat = df_cat.copy()

        if subdomain_or_product:
            term = subdomain_or_product.strip().lower()
            mask = (
                matched_cat["subdominio"].astype(str).str.lower().str.contains(term, na=False)
                | matched_cat["producto"].astype(str).str.lower().str.contains(term, na=False)
                | matched_cat["fuente"].astype(str).str.lower().str.contains(term, na=False)
            )
            matched_cat = matched_cat[mask]

        if only_unloaded and "status" in matched_cat.columns:
            matched_cat = matched_cat[
                matched_cat["status"].astype(str).str.lower().str.contains("no cargada", na=False)
            ]

        # Si el usuario especificó una lista de tablas concretas (ej. 46 de 180)
        if selected_tables:
            upper_sel = [t.strip().upper() for t in selected_tables]
            # Buscar en todo el catálogo operativo esas tablas (incluso si están en subdominios hermanos)
            cat_for_sel = matched_cat[matched_cat["tabla"].astype(str).str.upper().isin(upper_sel)]
            if len(cat_for_sel["tabla"].dropna().unique()) < len(upper_sel):
                # Completar con búsqueda global en df_cat para tablas de subdominios hermanos
                cat_global = df_cat[df_cat["tabla"].astype(str).str.upper().isin(upper_sel)]
                matched_cat = pd.concat([cat_for_sel, cat_global]).drop_duplicates()
            else:
                matched_cat = cat_for_sel
            unique_tables = [t.strip() for t in selected_tables]
        else:
            if len(matched_cat) == 0 and connection_name:
                matched_cols_cnx = df_cols[df_cols["connection_name"] == connection_name]
                unique_tables = list(matched_cols_cnx["table_name"].unique())
            else:
                unique_tables = list(matched_cat["tabla"].dropna().unique())

        # Inferir Dominio, Subdominio y Producto desde las filas coincidentes del catálogo
        domain_name = (
            matched_cat["dominio"].dropna().mode().iloc[0]
            if not matched_cat.empty and not matched_cat["dominio"].dropna().empty
            else "General"
        )
        subdomain_name = (
            matched_cat["subdominio"].dropna().mode().iloc[0]
            if not matched_cat.empty and not matched_cat["subdominio"].dropna().empty
            else (subdomain_or_product or "General")
        )
        product_mode = (
            matched_cat["producto"].dropna().mode().iloc[0]
            if not matched_cat.empty and "producto" in matched_cat.columns and not matched_cat["producto"].dropna().empty
            else to_snake(subdomain_name).upper()
        )

        # Pre-filtrar ecp_columns por el conjunto de tablas (case-insensitive)
        upper_unique = {str(t).strip().upper() for t in unique_tables}
        cols_for_tables = df_cols[df_cols["table_name"].astype(str).str.upper().isin(upper_unique)]

        tables_result: List[TableMetadata] = []
        inferred_connections = []

        for t_name in unique_tables:
            t_str = str(t_name).strip()
            t_upper = t_str.upper()
            clean_table = to_snake(t_str)

            # 1. Buscar fila(s) en 01_Catalogo_Operativo
            cat_rows = matched_cat[matched_cat["tabla"].astype(str).str.upper() == t_upper]
            if cat_rows.empty:
                cat_rows = df_cat[df_cat["tabla"].astype(str).str.upper() == t_upper]

            # 2. Buscar columnas físicas en ecp_columns
            t_cols = cols_for_tables[cols_for_tables["table_name"].astype(str).str.upper() == t_upper]
            if connection_name and not t_cols[t_cols["connection_name"] == connection_name].empty:
                t_cols = t_cols[t_cols["connection_name"] == connection_name]

            # Si hay múltiples conexiones en ecp_columns para la misma tabla, preferir la de DEV
            table_conn = connection_name
            table_schema_from_cols = None
            if not t_cols.empty:
                conns_available = t_cols["connection_name"].dropna().unique()
                dev_conns = [c for c in conns_available if "dev" in str(c).lower()]
                chosen_raw_conn = dev_conns[0] if dev_conns else conns_available[0]
                t_cols = t_cols[t_cols["connection_name"] == chosen_raw_conn]
                table_conn = self._homologate_dev_connection(chosen_raw_conn)
                if "schema_name" in t_cols.columns and not t_cols["schema_name"].dropna().empty:
                    table_schema_from_cols = str(t_cols["schema_name"].dropna().iloc[0])

            # Si no estaba en ecp_columns, revisar conexion_yaml_generado del catálogo
            if not table_conn and not cat_rows.empty and "conexion_yaml_generado" in cat_rows.columns:
                c_yml = cat_rows["conexion_yaml_generado"].dropna()
                if not c_yml.empty:
                    table_conn = self._homologate_dev_connection(str(c_yml.iloc[0]))

            if table_conn:
                inferred_connections.append(table_conn)

            # 3. Extraer schema_real, producto, tecnología y ruta landing desde el catálogo
            source_schema = table_schema_from_cols or "dbo"
            if not cat_rows.empty and "schema_real" in cat_rows.columns:
                s_vals = [
                    str(v) for v in cat_rows["schema_real"].dropna().unique()
                    if str(v).upper() not in ("SYNAPSE", "SAP", "NONE", "NAN")
                ]
                if not table_schema_from_cols and s_vals:
                    source_schema = s_vals[0]

            prod_name = product_mode
            if not cat_rows.empty and "producto" in cat_rows.columns and not cat_rows["producto"].dropna().empty:
                prod_name = str(cat_rows["producto"].dropna().iloc[0])

            source_tech = "Database"
            if not cat_rows.empty and "tecnologia_de_origen" in cat_rows.columns and not cat_rows["tecnologia_de_origen"].dropna().empty:
                tech_vals = [str(v) for v in cat_rows["tecnologia_de_origen"].dropna().unique() if "pendiente" not in str(v).lower()]
                source_tech = tech_vals[0] if tech_vals else str(cat_rows["tecnologia_de_origen"].dropna().iloc[0])

            # Extraer ruta landing y tipo de carga si están documentados en observaciones_para_validacion
            landing_path = f"Ecopetrol/{prod_name}/Tablas/{t_str}"
            load_type = "FullLoad"
            if not cat_rows.empty and "observaciones_para_validacion" in cat_rows.columns:
                for obs in cat_rows["observaciones_para_validacion"].dropna():
                    obs_str = str(obs)
                    m_ruta = re.search(r"Files/(Ecopetrol/[^\s;]+)", obs_str)
                    if m_ruta:
                        raw_p = m_ruta.group(1)
                        # Limpiar sufijos /Full/YYYY/MM/DD
                        raw_p = re.sub(r"/(Full|Incremental|Inicial)(/\d{4}/\d{2}/\d{2})?/?$", "", raw_p, flags=re.IGNORECASE)
                        landing_path = raw_p
                    if "incremental" in obs_str.lower():
                        load_type = "DeltaLoad"

            # 4. Clasificación para Synapse (Directriz de Arquitectura)
            syn_match = df_syn[df_syn["tabla"].astype(str).str.lower() == t_str.lower()]
            is_synapse = "synapse" in str(source_tech).lower() or "syn" in str(table_conn or "").lower() or not syn_match.empty

            classification = "CURATED"
            syn_info = {}
            if is_synapse and not syn_match.empty:
                syn_row = syn_match.iloc[0]
                pipe = str(syn_row.get("pipeline", ""))
                act = str(syn_row.get("actividad", ""))
                tipo_fuente = str(syn_row.get("tipo_fuente", ""))
                servidor_fuente = str(syn_row.get("servidor_fuente", ""))
                syn_info = {
                    "pipeline": pipe,
                    "actividad": act,
                    "tipo_fuente": tipo_fuente,
                    "servidor_fuente": servidor_fuente,
                }
                if "sp" in act.lower() or "proc" in act.lower() or "desconocido" in pipe.lower() or (pd.notna(servidor_fuente) and servidor_fuente not in ("nan", "None", "")):
                    classification = "COMPATIBILITY"

            # 5. Construir lista de columnas deduplicadas
            col_list: List[ColumnMetadata] = []
            if not t_cols.empty:
                seen_cols = set()
                ord_pos = 1
                for _, r in t_cols.iterrows():
                    orig_c = str(r["column_name"]).strip()
                    if orig_c.upper() in seen_cols:
                        continue
                    seen_cols.add(orig_c.upper())
                    clean_c = to_snake(orig_c)
                    final_c, had_collision = fix_collision(clean_c)
                    orig_t = str(r.get("column_type", "STRING"))
                    spk_t = map_spark_type(orig_t, final_c)
                    tsql_t = map_tsql_type(orig_t, final_c)
                    col_list.append(ColumnMetadata(
                        original_name=orig_c,
                        clean_name=final_c,
                        spark_type=spk_t,
                        tsql_type=tsql_t,
                        is_collision=had_collision,
                        ordinal_position=ord_pos
                    ))
                    ord_pos += 1
            else:
                col_list.append(ColumnMetadata(
                    original_name="id",
                    clean_name="id",
                    spark_type="BIGINT",
                    tsql_type="BIGINT",
                    is_collision=False,
                    ordinal_position=1
                ))

            source_sys = "Synapse" if is_synapse else ("SAP" if "sap" in str(source_tech).lower() else "SQLServer")

            tables_result.append(TableMetadata(
                table_name=t_str,
                clean_table_name=clean_table,
                source_system=source_sys,
                source_schema=str(source_schema),
                technology=str(source_tech),
                classification=classification,
                domain=str(domain_name),
                subdomain=str(subdomain_name),
                product=str(prod_name),
                columns=col_list,
                synapse_details=syn_info,
                connection_name=table_conn,
                landing_path=landing_path,
                load_type=load_type,
                copy_enabled=True
            ))

        primary_conn = connection_name or (pd.Series(inferred_connections).mode().iloc[0] if inferred_connections else None)

        return {
            "dominio": str(domain_name),
            "dominio_slug": to_snake(str(domain_name)),
            "subdominio": str(subdomain_name),
            "subdominio_slug": to_snake(str(subdomain_name)),
            "product": str(product_mode),
            "product_slug": to_snake(str(product_mode)),
            "connection_name": primary_conn,
            "total_tablas": len(tables_result),
            "tablas_curated": len([t for t in tables_result if t.classification == "CURATED"]),
            "tablas_compatibility": len([t for t in tables_result if t.classification == "COMPATIBILITY"]),
            "tablas": tables_result
        }
