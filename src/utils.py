"""
Utilidades de normalización, mapeo de tipos y manejo de colisiones
según las normas oficiales de Microsoft Fabric y Ecopetrol.
"""
import re
import unicodedata

# Campos de auditoría obligatorios en Ecopetrol
COLUMNAS_AUDITORIA_SILVER = [
    ("fecha_creacion", "TIMESTAMP"),
    ("fecha_actualizacion", "TIMESTAMP"),
    ("nombre_proceso", "STRING"),
]

COLUMNAS_AUDITORIA_GOLD = [
    ("fecha_creacion", "DATETIME2"),
    ("fecha_actualizacion", "DATETIME2"),
    ("nombre_proceso", "VARCHAR(100)"),
]

# Nombres reservados para evitar colisión con columnas de la fuente
RENOMBRES_COLISION_AUDITORIA = {
    "fecha_creacion": "fecha_creacion_fuente",
    "fecha_actualizacion": "fecha_actualizacion_fuente",
    "nombre_proceso": "nombre_proceso_fuente",
}


def to_snake(text: str) -> str:
    """
    Convierte cualquier nombre a snake_case estrictamente en minúsculas y caracteres [a-z0-9_].
    Maneja CamelCase, PascalCase, acentos y caracteres especiales.
    """
    if not isinstance(text, str) or not text.strip():
        return ""
    
    # Quitar acentos/diacríticos
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    
    # Separar CamelCase / PascalCase
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    
    # Reemplazar no alfanuméricos por guion bajo
    s = re.sub(r"[^a-zA-Z0-9_]", "_", s).lower()
    
    # Colapsar guiones bajos repetidos
    s = re.sub(r"_+", "_", s).strip("_")
    return s


def fix_collision(col_clean: str) -> tuple[str, bool]:
    """
    Evalúa si un nombre normalizado colisiona con una columna reservada de auditoría.
    Retorna (nombre_final, fue_colision).
    """
    if col_clean in RENOMBRES_COLISION_AUDITORIA:
        return RENOMBRES_COLISION_AUDITORIA[col_clean], True
    return col_clean, False


def map_spark_type(orig_type: str, col_name_clean: str = "") -> str:
    """
    Mapea tipos de datos de orígenes heterogéneos (SQL, Oracle, SAP, Synapse)
    al estándar tipado estricto de Spark / Delta Lake según las guías de Ecopetrol.
    """
    if not orig_type:
        tokens = (col_name_clean or "").split("_")
        if tokens and tokens[0] in ("id", "sk", "fk") or (tokens and tokens[-1] == "id"):
            return "BIGINT"
        if any(t in ("fecha", "date", "dtm") for t in tokens):
            return "TIMESTAMP"
        if col_name_clean.startswith(("vlr_", "val_", "monto", "precio", "porc")):
            return "DECIMAL(38,10)"
        if any(t in ("ano", "mes", "dia") for t in tokens):
            return "INTEGER"
        return "STRING"

    t = str(orig_type).upper().strip()

    # Enteros
    if "BIGINT" in t:
        return "BIGINT"
    if any(k in t for k in ["TINYINT", "SMALLINT", "INT", "INTEGER"]):
        return "INTEGER"

    # Booleanos
    if any(k in t for k in ["BIT", "BOOLEAN", "BOOL"]):
        return "BOOLEAN"

    # Fechas y Horas
    if t == "DATE":
        return "DATE"
    if any(k in t for k in ["DATETIME", "TIMESTAMP", "DATETIME2", "SMALLDATETIME", "TIME"]):
        return "TIMESTAMP"

    # Numéricos / Decimales
    match_dec = re.search(r"(?:DECIMAL|NUMERIC|NUMBER)\s*\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\)", t)
    if match_dec:
        precision = min(int(match_dec.group(1)), 38)
        scale = min(int(match_dec.group(2) or 0), precision)
        return f"DECIMAL({precision},{scale})"
    if any(k in t for k in ["DECIMAL", "NUMERIC", "NUMBER", "FLOAT", "DOUBLE", "REAL"]):
        if "DOUBLE" in t or "FLOAT" in t or "REAL" in t:
            return "DOUBLE"
        return "DECIMAL(38,10)"
    if "MONEY" in t:
        return "DECIMAL(19,4)"

    # Binarios
    if any(k in t for k in ["BINARY", "VARBINARY", "IMAGE", "BLOB"]):
        return "BINARY"

    # Cadenas por defecto
    return "STRING"


def map_tsql_type(orig_type: str, col_name_clean: str = "") -> str:
    """
    Mapea tipos de datos a T-SQL estándar para Microsoft Fabric Data Warehouse (Gold).
    """
    st = map_spark_type(orig_type, col_name_clean)
    if st == "BIGINT":
        return "BIGINT"
    if st == "INTEGER":
        return "INT"
    if st == "BOOLEAN":
        return "BIT"
    if st == "DATE":
        return "DATE"
    if st == "TIMESTAMP":
        return "DATETIME2"
    if st.startswith("DECIMAL"):
        return st
    if st == "DOUBLE":
        return "FLOAT"
    if st == "BINARY":
        return "VARBINARY(MAX)"
    return "VARCHAR(255)"
