"""Consultas de SOLO LECTURA contra un SQL pool dedicado de Azure Synapse.

Credenciales: archivo .env (nunca se imprime). Se busca en este orden:
  1. la ruta de la variable de entorno SYNAPSE_ENV_FILE
  2. .env en el directorio actual o en cualquiera de sus padres
Claves: SYNAPSE_SERVER, SYNAPSE_DATABASE, SYNAPSE_AUTH (SqlPassword | ActiveDirectoryPassword |
ActiveDirectoryInteractive | ActiveDirectoryServicePrincipal ...), SYNAPSE_USER, SYNAPSE_PASSWORD.

Uso:
  python synapse_query.py "SELECT ..."                         imprime el resultado
  python synapse_query.py -f ../sql/02_objetos.sql -p esquemas=Talento_Humano_PR -o objetos.csv
Parámetros de plantilla: {nombre} en el .sql; -p nombre=v1,v2 -> 'v1','v2' (identificadores validados).
"""
import argparse
import csv
import os
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

READ_ONLY = re.compile(r"^\s*((--[^\n]*\n)|\s)*(select|with)\b", re.I)
FORBIDDEN = re.compile(r"\b(insert|update|delete|merge|drop|alter|create|truncate|exec|execute|grant|revoke|deny|backup|restore)\b", re.I)
SAFE_ID = re.compile(r"^[A-Za-z0-9_.\[\]%#$ -]+$")


def find_env() -> Path:
    p = os.environ.get("SYNAPSE_ENV_FILE")
    if p and Path(p).is_file():
        return Path(p)
    for d in [Path.cwd(), *Path.cwd().parents]:
        if (d / ".env").is_file():
            return d / ".env"
    sys.exit("No se encontró .env (define SYNAPSE_ENV_FILE o crea .env en el proyecto).")


def load_env(path: Path) -> dict:
    env = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def connect():
    import pyodbc
    env = load_env(find_env())
    auth = env.get("SYNAPSE_AUTH", "SqlPassword")
    parts = ["Driver={ODBC Driver 18 for SQL Server}", f"Server=tcp:{env['SYNAPSE_SERVER']},1433",
             f"Database={env['SYNAPSE_DATABASE']}", "Encrypt=yes", "TrustServerCertificate=no",
             "Connection Timeout=60", "ApplicationIntent=ReadOnly"]
    if auth != "SqlPassword":
        parts.append(f"Authentication={auth}")
    if env.get("SYNAPSE_USER"):
        parts.append(f"UID={env['SYNAPSE_USER']}")
    if env.get("SYNAPSE_PASSWORD") and auth != "ActiveDirectoryInteractive":
        parts.append(f"PWD={{{env['SYNAPSE_PASSWORD']}}}")
    try:
        return pyodbc.connect(";".join(parts), autocommit=True)
    except pyodbc.Error as e:  # mensaje del driver, nunca la cadena de conexión
        sys.exit(f"Error de conexión: {e.args[-1] if e.args else e}")


def render(sql: str, params: dict) -> str:
    """Sustituye {nombre}. Si el valor tiene comas -> lista de literales; si no, el texto validado."""
    def rep(m):
        k = m.group(1)
        if k not in params:
            sys.exit(f"Falta el parámetro -p {k}=...")
        vals = [v.strip() for v in str(params[k]).split(",") if v.strip()]
        for v in vals:
            if not SAFE_ID.match(v) or "'" in v:
                sys.exit(f"Valor no permitido para {k}: {v!r}")
        # dentro de comillas en la plantilla ('%{patron}%') se inserta tal cual; si no, como lista
        before = sql[:m.start()]
        quoted = before.count("'") % 2 == 1
        return vals[0] if quoted else ", ".join(f"'{v}'" for v in vals)
    return re.sub(r"\{([a-z_]+)\}", rep, sql)


def check(sql: str):
    body = re.sub(r"--[^\n]*", " ", sql)
    if not READ_ONLY.match(sql) or FORBIDDEN.search(re.sub(r"'[^']*'", "''", body)):
        sys.exit("Solo se permiten consultas SELECT / WITH.")


def run(sql: str, conn=None):
    check(sql)
    conn = conn or connect()
    cur = conn.cursor()
    cur.execute(sql)
    cols = [c[0] for c in cur.description]
    return cols, cur.fetchall()


def write_csv(path, cols, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sql", nargs="?")
    ap.add_argument("-f", "--file")
    ap.add_argument("-p", "--param", action="append", default=[], help="nombre=valor[,valor]")
    ap.add_argument("-o", "--out")
    ap.add_argument("--max", type=int, default=200, help="filas a mostrar en consola")
    a = ap.parse_args()
    sql = Path(a.file).read_text(encoding="utf-8") if a.file else a.sql
    if not sql:
        ap.error("indica una consulta o -f archivo.sql")
    sql = render(sql, dict(p.split("=", 1) for p in a.param))
    cols, rows = run(sql)
    if a.out:
        write_csv(a.out, cols, rows)
        print(f"{len(rows)} filas -> {a.out}")
    else:
        print(" | ".join(cols))
        for r in rows[: a.max]:
            print(" | ".join("" if v is None else str(v) for v in r))
        print(f"({len(rows)} filas)")


if __name__ == "__main__":
    main()
