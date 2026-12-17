"""Extrae el linaje a nivel de objeto de uno o varios esquemas de Synapse (solo metadatos).

Corre las consultas de ../sql y deja en --out:
  inventario.csv           objetos por esquema y tipo                       (01)
  objetos.csv              tablas, vistas, SPs y funciones con fechas       (02)
  definiciones.csv         SQL de vistas, SPs y funciones                   (03)
  tablas_externas.csv      stg.* -> ruta en el Data Lake                     (04)
  filas.csv                filas por tabla (estadísticas de particiones)    (05)
  columnas.csv             columnas de tablas y vistas                      (06, con --columnas)
  fileowners.csv           configuración de ingesta aud.FileOwners          (10, con --fileowners)
  dependencias.csv         por módulo: qué escribe, qué lee, qué ejecuta, qué funciones usa
  aristas.csv              grafo origen -> destino (vía módulo) para recorrer el linaje
  stg_a_origen.csv         tablas externas usadas -> ruta -> fila de FileOwners que la escribe

Ejemplo:
  python extraer_linaje.py --esquema Talento_Humano_PR --out linaje_pr --fileowners Talento_Humano,Talento_Humano_AUTF
"""
import argparse
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synapse_query as sq  # noqa: E402

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
csv.field_size_limit(10 ** 9)

# ----------------------------------------------------------------------------- parseo de SQL
NAME = r"((?:\[?[A-Za-z0-9_#$]+\]?\s*\.\s*){0,2}\[?[A-Za-z0-9_#$]+\]?)"
WRITE = re.compile(r"\b(?:INSERT\s+INTO|INSERT|UPDATE|TRUNCATE\s+TABLE|DELETE\s+FROM|MERGE\s+INTO|MERGE|"
                   r"CREATE\s+TABLE|DROP\s+TABLE(?:\s+IF\s+EXISTS)?|RENAME\s+OBJECT(?:::)?)\s+" + NAME, re.I)
READ = re.compile(r"\b(?:FROM|JOIN|APPLY)\s+" + NAME, re.I)
EXEC = re.compile(r"\bEXEC(?:UTE)?\s+(?:@\w+\s*=\s*)?" + NAME, re.I)
FUNC = re.compile(r"\b((?:\[?\w+\]?\.)\[?\w+\]?)\s*\(", re.I)
KEYWORDS = {"select", "where", "set", "values", "as", "on", "with", "the", "into", "table"}


def strip_sql(s: str) -> str:
    s = re.sub(r"/\*.*?\*/", " ", s or "", flags=re.S)
    s = re.sub(r"--[^\n]*", " ", s)
    return re.sub(r"'(?:[^']|'')*'", "''", s)  # literales fuera: evita falsos FROM dentro de textos


def clean(n: str) -> str:
    return re.sub(r"\s+", "", n.replace("[", "").replace("]", ""))


def deps(definition: str, tables_known: set):
    d = strip_sql(definition)
    w = {clean(x) for x in WRITE.findall(d)}
    r = {clean(x) for x in READ.findall(d)}
    e = {clean(x) for x in EXEC.findall(d)}
    f = {clean(x) for x in FUNC.findall(d)}
    drop = lambda s: {x for x in s if not x.startswith(("#", "@")) and x.lower() not in KEYWORDS and not x.startswith("(")}
    w, r, e = drop(w), drop(r), drop(e)
    # esquema.objeto( que no sea una tabla escrita/leída: INSERT INTO esq.tabla (cols) no es una función
    tablas = {x.lower() for x in w | r} | tables_known
    f = {x for x in f if x.lower() not in tablas and len(x.split(".")[0]) > 2}
    return w, r, e, f


def run_template(conn, name, params, out_dir, out_name):
    sql = sq.render((SQL_DIR / name).read_text(encoding="utf-8"), params)
    try:
        cols, rows = sq.run(sql, conn)
    except Exception as ex:  # p. ej. sin permiso VIEW DATABASE STATE para filas
        print(f"  ! {name}: {str(ex).splitlines()[0][:200]}")
        return [], []
    sq.write_csv(out_dir / out_name, cols, rows)
    print(f"  {name:28} {len(rows):6} filas -> {out_name}")
    return cols, rows


def norm_path(p: str) -> str:
    return re.sub(r"/+", "/", str(p or "").strip("/ ").lower())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--esquema", action="append", required=True, help="esquema a trazar (repetible)")
    ap.add_argument("--stg", default="stg", help="esquema(s) de tablas externas, separados por coma")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fileowners", help="SubProcess de aud.FileOwners a cruzar, separados por coma")
    ap.add_argument("--columnas", action="store_true", help="exportar también columnas")
    ap.add_argument("--desde", help="no consultar Synapse: reprocesar los CSV de una extracción previa en esta carpeta")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    esq = ",".join(a.esquema)
    fo = []

    if a.desde:
        src = Path(a.desde)

        def rd(name):
            f = src / name
            if not f.is_file():
                return [], []
            with open(f, encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.reader(fh))
            return rows[0], rows[1:]
        print(f"Reprocesando CSV de {src} (sin conexión)…")
        _, objs = rd("objetos.csv")
        _, mods = rd("definiciones.csv")
        _, ext = rd("tablas_externas.csv")
        fo_cols, fo = rd("fileowners.csv")
        fo = [dict(zip(fo_cols, r)) for r in fo]
    else:
        conn = sq.connect()
        print("Extrayendo catálogo…")
        run_template(conn, "01_inventario_esquemas.sql", {"esquemas": esq}, out, "inventario.csv")
        _, objs = run_template(conn, "02_objetos.sql", {"esquemas": esq}, out, "objetos.csv")
        _, mods = run_template(conn, "03_definiciones.sql", {"esquemas": esq}, out, "definiciones.csv")
        _, ext = run_template(conn, "04_tablas_externas.sql", {"esquemas_stg": a.stg}, out, "tablas_externas.csv")
        run_template(conn, "05_filas_por_tabla.sql", {"esquemas": esq}, out, "filas.csv")
        if a.columnas:
            run_template(conn, "06_columnas.sql", {"esquemas": esq}, out, "columnas.csv")
        if a.fileowners:
            fo_cols, fo = run_template(conn, "10_fileowners_detalle.sql", {"subprocesos": a.fileowners}, out, "fileowners.csv")
            fo = [dict(zip(fo_cols, r)) for r in fo]

    # ------------------------------------------------------------------ dependencias
    canon = {}  # nombre en minúsculas -> nombre tal como está en el catálogo
    for r in objs:
        canon[f"{r[0]}.{r[1]}".lower()] = f"{r[0]}.{r[1]}"
    for r in mods:
        canon[r[0].lower()] = r[0]
    for r in ext:
        canon[r[0].lower()] = r[0]

    tables_known = {f"{r[0]}.{r[1]}".lower() for r in objs if "TABLE" in str(r[2]).upper()} | {r[0].lower() for r in ext}

    def fix(x):
        """Nombre canónico; los nombres sin esquema se resuelven por sufijo o se descartan (alias, CTE)."""
        if x.lower() in canon:
            return canon[x.lower()]
        if "." in x:
            return x
        hits = [v for k, v in canon.items() if k.endswith("." + x.lower())]
        return hits[0] if len(hits) == 1 else None

    dep_rows, edges = [], []
    for obj, typ, _, definition in mods:
        w, r, e, f = deps(definition, tables_known)
        w, r, e, f = ({fix(x) for x in s} - {None} for s in (w, r, e, f))
        lee = sorted(r - (w if typ != "VIEW" else set()))
        auto = sorted(r & w) if typ != "VIEW" else []
        dep_rows.append([obj, typ, "\n".join(sorted(w)), "\n".join(lee), "\n".join(auto), "\n".join(sorted(e)), "\n".join(sorted(f))])
        destinos = sorted(w) if typ != "VIEW" else [obj]
        for dst in destinos:
            for src in lee:
                edges.append([src, dst, obj, typ])
            for fn in sorted(f):
                edges.append([fn, dst, obj, "FUNCTION_CALL"])
        for ex in sorted(e):
            edges.append([obj, ex, obj, "EXEC"])
    sq.write_csv(out / "dependencias.csv", ["objeto", "tipo", "escribe", "lee", "lee_y_escribe_misma_tabla", "ejecuta", "funciones"], dep_rows)
    sq.write_csv(out / "aristas.csv", ["origen", "destino", "via_modulo", "tipo"], edges)
    print(f"  dependencias.csv              {len(dep_rows):6} módulos, {len(edges)} aristas")

    # ------------------------------------------------------------------ stg -> ruta -> FileOwners
    usados = defaultdict(set)
    for src, dst, via, typ in edges:
        usados[src.lower()].add(via)
    for fo_r in fo:
        fo_r["_sink"] = norm_path(fo_r.get("SinkFilePath"))
        fo_r["_full"] = norm_path(f"{fo_r.get('SinkFilePath', '')}/{fo_r.get('SinkFileName', '')}")
    stg_rows = []
    for tabla, location, ds, ds_loc, ff, fmt, *_ in ext:
        if tabla.lower() not in usados:
            continue
        loc = norm_path(re.sub(r"\.parquet$", "", location or "", flags=re.I))
        m = [x for x in fo if x["_full"] == loc] or [x for x in fo if x["_sink"] == loc] or \
            [x for x in fo if x["_sink"].startswith(loc + "/")] or [x for x in fo if loc.startswith(x["_sink"] + "/")]
        regla = ("carpeta padre: lee Hot + Cold" if len(m) > 1 else "") if m else ("sin fila en FileOwners" if fo else "")
        stg_rows.append([tabla, "\n".join(sorted(usados[tabla.lower()])), location, ds, ds_loc, fmt,
                         "; ".join(sorted({f"{x['SubProcess']}/{x['Process']}" for x in m})),
                         "; ".join(sorted({str(x['Source']) for x in m})),
                         "; ".join(sorted({str(x['SourceFileName']).strip() for x in m})),
                         "; ".join(sorted({str(x['IndRecordActive']) for x in m})), regla])
    sq.write_csv(out / "stg_a_origen.csv", ["tabla_externa", "usada_por", "location", "data_source", "ds_location", "formato",
                                           "fileowners_subprocess", "fileowners_source", "objeto_origen", "activa", "observacion"], stg_rows)
    print(f"  stg_a_origen.csv              {len(stg_rows):6} tablas externas usadas")
    print(f"Listo -> {out.resolve()}")


if __name__ == "__main__":
    main()
