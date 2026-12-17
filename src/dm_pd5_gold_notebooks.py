"""
Generador de Notebooks PySpark Ejecutables (Capa Gold) para el piloto DM_PD5.

Traduce 1:1 la lógica real de los Dataflows de DF-AEU-ECP-DEV-DMPDJ5:
  - 6 Dimensiones cuyas fuentes ya existen en Silver (dim_tipo_pt, dim_tipo_ais, dim_usuario,
    dim_estado_pt, dim_estado_ais, dim_area)
  - 2 Hechos principales (th_permiso / vm_permiso, th_aislamiento / vm_aislamiento)
    con todos sus lookups a dimensiones, fechas (19000101 default), comodines (-1),
    SHA2-256 HashKey y upsert SCD1 en Delta Lake.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Dict, List, Tuple

from .adf_to_pyspark import _make_ipynb


SCD1_HELPER_CODE = '''from pyspark.sql import functions as F, Window

def upsert_dimension_scd1(
    df_new,
    target_fqn: str,
    vm_fqn: str,
    sk_col: str,
    nat_keys: list,
    hash_expr,
    vm_cols: list,
    wildcard_row: dict,
    nombre_proceso: str,
):
    df_staged = (
        df_new
        .withColumn("HASHKEY", hash_expr)
        .dropDuplicates(nat_keys)
    )

    if spark.catalog.tableExists(target_fqn):
        df_cur = spark.table(target_fqn).filter(F.col(sk_col) != -1)
        max_sk = df_cur.agg(F.coalesce(F.max(sk_col), F.lit(0))).collect()[0][0]

        df_changed = df_staged.alias("n").join(
            df_cur.select(F.col("HASHKEY").alias("_hk_cur")),
            F.col("n.HASHKEY") == F.col("_hk_cur"),
            "left_anti",
        )

        join_cond = [F.col(f"n.{k}") == F.col(f"c.{k}") for k in nat_keys]
        df_matched = (
            df_changed.alias("n")
            .join(
                df_cur.select(sk_col, *nat_keys, "FECHA_INSERCION").alias("c"),
                join_cond,
                "left",
            )
            .withColumn("_existing_sk", F.col(f"c.{sk_col}"))
            .withColumn("FECHA_INSERCION", F.coalesce(F.col("c.FECHA_INSERCION"), F.current_timestamp()))
            .withColumn("FECHA_MODIFICACION", F.current_timestamp())
            .select("n.*", "_existing_sk", "FECHA_INSERCION", "FECHA_MODIFICACION")
        )

        df_updates = (
            df_matched.filter(F.col("_existing_sk").isNotNull())
            .withColumn(sk_col, F.col("_existing_sk"))
            .drop("_existing_sk")
        )
        df_inserts = (
            df_matched.filter(F.col("_existing_sk").isNull())
            .withColumn(sk_col, (F.row_number().over(Window.orderBy(*nat_keys)) + F.lit(max_sk)).cast("int"))
            .drop("_existing_sk")
        )

        df_unchanged = df_cur.alias("c").join(
            df_changed.select(*nat_keys).alias("u"),
            [F.col(f"c.{k}") == F.col(f"u.{k}") for k in nat_keys],
            "left_anti",
        )
        df_combined = (
            df_unchanged
            .unionByName(
                df_updates
                .withColumn("fecha_creacion", F.col("FECHA_INSERCION"))
                .withColumn("fecha_actualizacion", F.col("FECHA_MODIFICACION"))
                .withColumn("nombre_proceso", F.lit(nombre_proceso)),
                allowMissingColumns=True,
            )
            .unionByName(
                df_inserts
                .withColumn("fecha_creacion", F.col("FECHA_INSERCION"))
                .withColumn("fecha_actualizacion", F.col("FECHA_MODIFICACION"))
                .withColumn("nombre_proceso", F.lit(nombre_proceso)),
                allowMissingColumns=True,
            )
        )
    else:
        df_combined = (
            df_staged
            .withColumn(sk_col, F.row_number().over(Window.orderBy(*nat_keys)).cast("int"))
            .withColumn("FECHA_INSERCION", F.current_timestamp())
            .withColumn("FECHA_MODIFICACION", F.current_timestamp())
            .withColumn("fecha_creacion", F.current_timestamp())
            .withColumn("fecha_actualizacion", F.current_timestamp())
            .withColumn("nombre_proceso", F.lit(nombre_proceso))
        )

    df_wild = spark.createDataFrame([wildcard_row]).withColumn(sk_col, F.lit(-1).cast("int"))
    df_final = df_wild.unionByName(df_combined, allowMissingColumns=True)

    df_final.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(target_fqn)
    df_vm = df_final.select(*vm_cols).withColumn("cb", F.lit(1).cast("bigint"))
    df_vm.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(vm_fqn)
    print(f"[OK] {target_fqn} y {vm_fqn} actualizadas: {df_final.count()} registros")
'''


DIM_SPECS: List[Tuple[str, str, str, str, str]] = [
    (
        "01_dim_nb_gld_df_adl_dim_tipo_pt.ipynb",
        "df_adl_dim_tipo_pt",
        "dim_tipo_pt",
        "vm_tipo_pt",
        '''df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.cow_permit_types")
df_new = df_raw.select(
    F.col("logid").cast("string").alias("COD_TIPO"),
    F.col("name").cast("string").alias("DESC_TIPO"),
    F.lit(origen).alias("ORIGEN"),
)
hash_expr = F.sha2(
    F.concat(
        F.coalesce(F.col("COD_TIPO"), F.lit("")),
        F.coalesce(F.col("DESC_TIPO"), F.lit("")),
        F.coalesce(F.col("ORIGEN"), F.lit("")),
    ),
    256,
)
upsert_dimension_scd1(
    df_new=df_new,
    target_fqn=f"{lh_gld_target}.{schema_gld}.dim_tipo_pt",
    vm_fqn=f"{lh_gld_target}.{schema_gld}.vm_tipo_pt",
    sk_col="TIPO_KEY",
    nat_keys=["COD_TIPO", "ORIGEN"],
    hash_expr=hash_expr,
    vm_cols=["TIPO_KEY", "COD_TIPO", "DESC_TIPO", "ORIGEN"],
    wildcard_row={"COD_TIPO": "-1", "DESC_TIPO": "No Aplica", "ORIGEN": origen},
    nombre_proceso=nombre_proceso,
)''',
    ),
    (
        "01_dim_nb_gld_df_adl_dim_tipo_ais.ipynb",
        "df_adl_dim_tipo_ais",
        "dim_tipo_ais",
        "vm_tipo_ais",
        '''df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.cow_isolation_types")
df_new = df_raw.select(
    F.col("logid").cast("string").alias("COD_TIPO"),
    F.col("description").cast("string").alias("DESC_TIPO"),
    F.lit(origen).alias("ORIGEN"),
)
hash_expr = F.sha2(
    F.concat(
        F.coalesce(F.col("COD_TIPO"), F.lit("")),
        F.coalesce(F.col("DESC_TIPO"), F.lit("")),
    ),
    256,
)
upsert_dimension_scd1(
    df_new=df_new,
    target_fqn=f"{lh_gld_target}.{schema_gld}.dim_tipo_ais",
    vm_fqn=f"{lh_gld_target}.{schema_gld}.vm_tipo_ais",
    sk_col="TIPO_KEY",
    nat_keys=["COD_TIPO", "ORIGEN"],
    hash_expr=hash_expr,
    vm_cols=["TIPO_KEY", "COD_TIPO", "DESC_TIPO", "ORIGEN"],
    wildcard_row={"COD_TIPO": "-1", "DESC_TIPO": "No Aplica", "ORIGEN": origen},
    nombre_proceso=nombre_proceso,
)''',
    ),
    (
        "01_dim_nb_gld_df_adl_dim_usuario.ipynb",
        "df_adl_dim_usuario",
        "dim_usuario",
        "vm_usuario",
        '''df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.personnel")
df_new = (
    df_raw.select(
        F.col("email").cast("string").alias("COD_USUARIO"),
        F.col("lastname").cast("string").alias("DESC_USUARIO"),
        F.lit(origen).alias("ORIGEN"),
    )
    .filter(F.col("COD_USUARIO").isNotNull())
    .dropDuplicates(["COD_USUARIO", "DESC_USUARIO", "ORIGEN"])
)
hash_expr = F.sha2(
    F.concat(
        F.coalesce(F.col("ORIGEN"), F.lit("")),
        F.coalesce(F.col("COD_USUARIO"), F.lit("")),
        F.coalesce(F.col("DESC_USUARIO"), F.lit("")),
    ),
    256,
)
upsert_dimension_scd1(
    df_new=df_new,
    target_fqn=f"{lh_gld_target}.{schema_gld}.dim_usuario",
    vm_fqn=f"{lh_gld_target}.{schema_gld}.vm_usuario",
    sk_col="USUARIO_KEY",
    nat_keys=["COD_USUARIO", "ORIGEN"],
    hash_expr=hash_expr,
    vm_cols=["USUARIO_KEY", "COD_USUARIO", "DESC_USUARIO", "ORIGEN"],
    wildcard_row={"COD_USUARIO": "-1", "DESC_USUARIO": "No Aplica", "ORIGEN": origen},
    nombre_proceso=nombre_proceso,
)''',
    ),
    (
        "01_dim_nb_gld_df_adl_dim_estado_pt.ipynb",
        "df_adl_dim_estado_pt",
        "dim_estado_pt",
        "vm_estado_pt",
        '''df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.cow_permits")
df_new = (
    df_raw.select(
        F.col("status").cast("string").alias("DESC_ESTADO"),
        F.col("sub_status").cast("string").alias("DESC_SUBESTADO"),
        F.lit(origen).alias("ORIGEN"),
    )
    .withColumn("COD_ESTADO", F.col("DESC_ESTADO"))
    .withColumn("COD_SUBESTADO", F.col("DESC_SUBESTADO"))
    .dropDuplicates(["DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN"])
)
hash_expr = F.sha2(
    F.concat(
        F.coalesce(F.col("DESC_ESTADO"), F.lit("")),
        F.coalesce(F.col("DESC_SUBESTADO"), F.lit("")),
        F.coalesce(F.col("ORIGEN"), F.lit("")),
    ),
    256,
)
upsert_dimension_scd1(
    df_new=df_new,
    target_fqn=f"{lh_gld_target}.{schema_gld}.dim_estado_pt",
    vm_fqn=f"{lh_gld_target}.{schema_gld}.vm_estado_pt",
    sk_col="ESTADO_KEY",
    nat_keys=["DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN"],
    hash_expr=hash_expr,
    vm_cols=["ESTADO_KEY", "COD_ESTADO", "DESC_ESTADO", "COD_SUBESTADO", "DESC_SUBESTADO", "ORIGEN"],
    wildcard_row={"COD_ESTADO": "-1", "DESC_ESTADO": "No Aplica", "COD_SUBESTADO": "-1", "DESC_SUBESTADO": "No Aplica", "ORIGEN": origen},
    nombre_proceso=nombre_proceso,
)''',
    ),
    (
        "01_dim_nb_gld_df_adl_dim_estado_ais.ipynb",
        "df_adl_dim_estado_ais",
        "dim_estado_ais",
        "vm_estado_ais",
        '''df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.cow_isolations")
df_new = (
    df_raw.select(
        F.col("status").cast("string").alias("DESC_ESTADO"),
        F.col("sub_status").cast("string").alias("DESC_SUBESTADO"),
        F.lit(origen).alias("ORIGEN"),
    )
    .withColumn("COD_ESTADO", F.col("DESC_ESTADO"))
    .withColumn("COD_SUBESTADO", F.col("DESC_SUBESTADO"))
    .dropDuplicates(["DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN"])
)
hash_expr = F.sha2(
    F.concat(
        F.coalesce(F.col("DESC_ESTADO"), F.lit("")),
        F.coalesce(F.col("DESC_SUBESTADO"), F.lit("")),
        F.coalesce(F.col("ORIGEN"), F.lit("")),
    ),
    256,
)
upsert_dimension_scd1(
    df_new=df_new,
    target_fqn=f"{lh_gld_target}.{schema_gld}.dim_estado_ais",
    vm_fqn=f"{lh_gld_target}.{schema_gld}.vm_estado_ais",
    sk_col="ESTADO_KEY",
    nat_keys=["DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN"],
    hash_expr=hash_expr,
    vm_cols=["ESTADO_KEY", "COD_ESTADO", "DESC_ESTADO", "COD_SUBESTADO", "DESC_SUBESTADO", "ORIGEN"],
    wildcard_row={"COD_ESTADO": "-1", "DESC_ESTADO": "No Aplica", "COD_SUBESTADO": "-1", "DESC_SUBESTADO": "No Aplica", "ORIGEN": origen},
    nombre_proceso=nombre_proceso,
)''',
    ),
    (
        "01_dim_nb_gld_df_adl_dim_area.ipynb",
        "df_adl_dim_area",
        "dim_area",
        "vm_area",
        '''df_ah = spark.table(f"{lh_slv_source}.{schema_slv}.area_hierarchy")
a3 = df_ah.alias("a3")
a2 = df_ah.alias("a2")
a1 = df_ah.alias("a1")

df_new = (
    a3.join(a2, F.col("a3.parent") == F.col("a2.name"), "left")
      .join(a1, F.col("a2.parent") == F.col("a1.name"), "left")
      .filter(
          F.col("a3.name").isNotNull()
          & F.col("a2.name").isNotNull()
          & F.col("a1.name").isNotNull()
          & F.col("a1.parent").isNull()
      )
      .select(
          F.col("a1.name").cast("string").alias("COD_AREA_1"),
          F.col("a1.description").cast("string").alias("DESC_AREA_1"),
          F.col("a2.name").cast("string").alias("COD_AREA_2"),
          F.col("a2.description").cast("string").alias("DESC_AREA_2"),
          F.col("a3.name").cast("string").alias("COD_AREA_3"),
          F.col("a3.description").cast("string").alias("DESC_AREA_3"),
          F.lit(origen).alias("ORIGEN"),
      )
)
hash_expr = F.sha2(
    F.concat_ws("||", "COD_AREA_1", "DESC_AREA_1", "COD_AREA_2", "DESC_AREA_2", "COD_AREA_3", "DESC_AREA_3", "ORIGEN"),
    256,
)
upsert_dimension_scd1(
    df_new=df_new,
    target_fqn=f"{lh_gld_target}.{schema_gld}.dim_area",
    vm_fqn=f"{lh_gld_target}.{schema_gld}.vm_area",
    sk_col="AREA_KEY",
    nat_keys=["COD_AREA_3", "COD_AREA_2", "COD_AREA_1", "ORIGEN"],
    hash_expr=hash_expr,
    vm_cols=["AREA_KEY", "COD_AREA_1", "DESC_AREA_1", "COD_AREA_2", "DESC_AREA_2", "COD_AREA_3", "DESC_AREA_3", "ORIGEN"],
    wildcard_row={
        "COD_AREA_1": "-1", "DESC_AREA_1": "No Aplica",
        "COD_AREA_2": "-1", "DESC_AREA_2": "No Aplica",
        "COD_AREA_3": "-1", "DESC_AREA_3": "No Aplica",
        "ORIGEN": origen,
    },
    nombre_proceso=nombre_proceso,
)''',
    ),
    (
        "01_dim_nb_gld_df_adl_dim_tipo_cer.ipynb",
        "df_adl_dim_tipo_cer",
        "dim_tipo_cer",
        "vm_tipo_cer",
        '''df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.cow_certificate_types")
df_new = df_raw.select(
    F.col("logid").cast("string").alias("COD_TIPO"),
    F.coalesce(F.col("name"), F.col("description")).cast("string").alias("DESC_TIPO"),
    F.lit(origen).alias("ORIGEN"),
)
hash_expr = F.sha2(F.concat(F.coalesce(F.col("COD_TIPO"), F.lit("")), F.coalesce(F.col("DESC_TIPO"), F.lit(""))), 256)
upsert_dimension_scd1(
    df_new=df_new,
    target_fqn=f"{lh_gld_target}.{schema_gld}.dim_tipo_cer",
    vm_fqn=f"{lh_gld_target}.{schema_gld}.vm_tipo_cer",
    sk_col="TIPO_KEY",
    nat_keys=["COD_TIPO", "ORIGEN"],
    hash_expr=hash_expr,
    vm_cols=["TIPO_KEY", "COD_TIPO", "DESC_TIPO", "ORIGEN"],
    wildcard_row={"COD_TIPO": "-1", "DESC_TIPO": "No Aplica", "ORIGEN": origen},
    nombre_proceso=nombre_proceso,
)''',
    ),
    (
        "01_dim_nb_gld_df_adl_dim_estado_cer.ipynb",
        "df_adl_dim_estado_cer",
        "dim_estado_cer",
        "vm_estado_cer",
        '''df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.cow_certificates")
df_new = (
    df_raw.select(
        F.col("status").cast("string").alias("DESC_ESTADO"),
        F.col("sub_status").cast("string").alias("DESC_SUBESTADO"),
        F.lit(origen).alias("ORIGEN"),
    )
    .withColumn("COD_ESTADO", F.col("DESC_ESTADO"))
    .withColumn("COD_SUBESTADO", F.col("DESC_SUBESTADO"))
    .dropDuplicates(["DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN"])
)
hash_expr = F.sha2(
    F.concat(
        F.coalesce(F.col("DESC_ESTADO"), F.lit("")),
        F.coalesce(F.col("DESC_SUBESTADO"), F.lit("")),
        F.coalesce(F.col("ORIGEN"), F.lit("")),
    ),
    256,
)
upsert_dimension_scd1(
    df_new=df_new,
    target_fqn=f"{lh_gld_target}.{schema_gld}.dim_estado_cer",
    vm_fqn=f"{lh_gld_target}.{schema_gld}.vm_estado_cer",
    sk_col="ESTADO_KEY",
    nat_keys=["DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN"],
    hash_expr=hash_expr,
    vm_cols=["ESTADO_KEY", "COD_ESTADO", "DESC_ESTADO", "COD_SUBESTADO", "DESC_SUBESTADO", "ORIGEN"],
    wildcard_row={"COD_ESTADO": "-1", "DESC_ESTADO": "No Aplica", "COD_SUBESTADO": "-1", "DESC_SUBESTADO": "No Aplica", "ORIGEN": origen},
    nombre_proceso=nombre_proceso,
)''',
    ),
    (
        "01_dim_nb_gld_df_adl_dim_empresa.ipynb",
        "df_adl_dim_empresa",
        "dim_empresa",
        "vm_empresa",
        '''df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.empresa")
emp_col = "empresa_ejecutora" if "empresa_ejecutora" in df_raw.columns else df_raw.columns[0]
df_new = (
    df_raw.select(
        F.col(emp_col).cast("string").alias("COD_EMPRESA"),
        F.col(emp_col).cast("string").alias("DESC_EMPRESA"),
        F.lit(origen).alias("ORIGEN"),
    )
    .filter(F.col("DESC_EMPRESA").isNotNull())
    .dropDuplicates(["DESC_EMPRESA", "ORIGEN"])
)
hash_expr = F.sha2(F.concat_ws("||", "COD_EMPRESA", "DESC_EMPRESA", "ORIGEN"), 256)
upsert_dimension_scd1(
    df_new=df_new,
    target_fqn=f"{lh_gld_target}.{schema_gld}.dim_empresa",
    vm_fqn=f"{lh_gld_target}.{schema_gld}.vm_empresa",
    sk_col="EMPRESA_KEY",
    nat_keys=["DESC_EMPRESA", "ORIGEN"],
    hash_expr=hash_expr,
    vm_cols=["EMPRESA_KEY", "COD_EMPRESA", "DESC_EMPRESA", "ORIGEN"],
    wildcard_row={"COD_EMPRESA": "-1", "DESC_EMPRESA": "No Aplica", "ORIGEN": origen},
    nombre_proceso=nombre_proceso,
)''',
    ),
    (
        "01_dim_nb_gld_df_adl_dim_ar.ipynb",
        "df_adl_dim_ar",
        "dim_ar",
        "vm_ar",
        '''df_ar = spark.table(f"{lh_slv_source}.{schema_slv}.cow_risk_management").alias("ar")
df_obs = spark.table(f"{lh_slv_source}.{schema_slv}.observaciones_ar").alias("obs")
obs_col = "observaciones" if "observaciones" in df_obs.columns else df_obs.columns[-1]
pid_col = "parentlogid" if "parentlogid" in df_obs.columns else df_obs.columns[0]

df_new = (
    df_ar.join(
        df_obs.select(F.col(pid_col).alias("_pid"), F.col(obs_col).alias("_obs")).dropDuplicates(["_pid"]),
        F.col("ar.parentlogid") == F.col("_pid"),
        "left",
    )
    .select(
        F.col("ar.auto_increment_display").cast("string").alias("COD_RIESGO"),
        F.col("ar.description").cast("string").alias("DESC_RIESGO"),
        F.coalesce(F.col("_obs"), F.lit("SIN INFORMACION")).cast("string").alias("OBSERVACIONES"),
        F.lit(origen).alias("ORIGEN"),
        F.col("ar.status").cast("string").alias("ESTADO"),
        F.col("ar.sub_status").cast("string").alias("SUBESTADO"),
    )
    .filter(F.col("COD_RIESGO").isNotNull())
)
hash_expr = F.sha2(F.concat_ws("||", "COD_RIESGO", "DESC_RIESGO", "OBSERVACIONES", "ORIGEN", "ESTADO", "SUBESTADO"), 256)
upsert_dimension_scd1(
    df_new=df_new,
    target_fqn=f"{lh_gld_target}.{schema_gld}.dim_ar",
    vm_fqn=f"{lh_gld_target}.{schema_gld}.vm_ar",
    sk_col="AR_KEY",
    nat_keys=["COD_RIESGO", "ORIGEN"],
    hash_expr=hash_expr,
    vm_cols=["AR_KEY", "COD_RIESGO", "DESC_RIESGO", "OBSERVACIONES", "ORIGEN", "ESTADO", "SUBESTADO"],
    wildcard_row={"COD_RIESGO": "-1", "DESC_RIESGO": "No Aplica", "OBSERVACIONES": "No Aplica", "ORIGEN": origen, "ESTADO": "No Aplica", "SUBESTADO": "No Aplica"},
    nombre_proceso=nombre_proceso,
)''',
    ),
]


TH_PERMISO_CODE = '''from pyspark.sql import functions as F, Window

# 1. Leer fuentes Silver (vía Shortcuts en lh_gld_dm_pd5) y Dimensiones Gold
df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.cow_permits").alias("p")
df_obs = spark.table(f"{lh_slv_source}.{schema_slv}.observaciones_ar").alias("obs")
df_ar_raw = spark.table(f"{lh_slv_source}.{schema_slv}.cow_risk_management").alias("ar_raw")

dim_est = spark.table(f"{lh_gld_target}.{schema_gld}.dim_estado_pt").alias("est")
dim_area = spark.table(f"{lh_gld_target}.{schema_gld}.dim_area").alias("area")
dim_usr = spark.table(f"{lh_gld_target}.{schema_gld}.dim_usuario").alias("usr")
dim_tipo = spark.table(f"{lh_gld_target}.{schema_gld}.dim_tipo_pt").alias("tipo")
dim_fecha = spark.table(f"{lh_gld_target}.{schema_gld}.dim_fecha")

has_emp = spark.catalog.tableExists(f"{lh_gld_target}.{schema_gld}.dim_empresa")
has_ar = spark.catalog.tableExists(f"{lh_gld_target}.{schema_gld}.dim_ar")

df_base = (
    df_raw
    .withColumn("ID_PERMISO", F.col("p.logid").cast("string"))
    .withColumn("FECHA_CREA", F.to_date(F.col("p.logdatetime")))
    .withColumn("FECHA_COMIENZO", F.to_date(F.col("p.start_date")))
    .withColumn("FECHA_FINALIZACION", F.to_date(F.col("p.end_date")))
    .withColumn("FECHA_PROGRAMACION_PT", F.to_date(F.col("p.planned_work_start")))
    .withColumn("ORIGEN", F.lit(origen))
)

# 2. Lookups a Dimensiones (replicando 1:1 df_adl_th_permiso)
df_joined = (
    df_base.alias("b")
    .join(
        dim_est.select("ESTADO_KEY", "DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN").dropDuplicates(["DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN"]).alias("est"),
        (F.coalesce(F.col("b.status"), F.lit("")) == F.coalesce(F.col("est.DESC_ESTADO"), F.lit("")))
        & (F.coalesce(F.col("b.sub_status"), F.lit("")) == F.coalesce(F.col("est.DESC_SUBESTADO"), F.lit("")))
        & (F.col("b.ORIGEN") == F.col("est.ORIGEN")),
        "left",
    )
    .join(
        dim_area.select("AREA_KEY", "COD_AREA_3", "ORIGEN").dropDuplicates(["COD_AREA_3", "ORIGEN"]).alias("area"),
        (F.col("b.area3") == F.col("area.COD_AREA_3")) & (F.col("b.ORIGEN") == F.col("area.ORIGEN")),
        "left",
    )
    .join(
        dim_usr.select("USUARIO_KEY", "COD_USUARIO", "ORIGEN").dropDuplicates(["COD_USUARIO", "ORIGEN"]).alias("usr"),
        (F.col("b.created_by") == F.col("usr.COD_USUARIO")) & (F.col("b.ORIGEN") == F.col("usr.ORIGEN")),
        "left",
    )
    .join(
        dim_tipo.select("TIPO_KEY", "DESC_TIPO", "ORIGEN").dropDuplicates(["DESC_TIPO", "ORIGEN"]).alias("tipo"),
        (F.col("b.permit_type") == F.col("tipo.DESC_TIPO")) & (F.col("b.ORIGEN") == F.col("tipo.ORIGEN")),
        "left",
    )
    .join(
        df_obs.select(F.col("parentlogid").alias("_obs_pid"), F.col("observaciones").alias("_obs_txt")).dropDuplicates(["_obs_pid"]),
        F.col("b.ID_PERMISO") == F.col("_obs_pid"),
        "left",
    )
    .join(
        dim_fecha.select(F.col("FECHA").alias("_fc_d"), F.col("FECHA_KEY").alias("_fc_k")),
        F.col("b.FECHA_CREA") == F.col("_fc_d"),
        "left",
    )
    .join(
        dim_fecha.select(F.col("FECHA").alias("_fi_d"), F.col("FECHA_KEY").alias("_fi_k")),
        F.col("b.FECHA_COMIENZO") == F.col("_fi_d"),
        "left",
    )
    .join(
        dim_fecha.select(F.col("FECHA").alias("_ff_d"), F.col("FECHA_KEY").alias("_ff_k")),
        F.col("b.FECHA_FINALIZACION") == F.col("_ff_d"),
        "left",
    )
    .join(
        dim_fecha.select(F.col("FECHA").alias("_fp_d"), F.col("FECHA_KEY").alias("_fp_k")),
        F.col("b.FECHA_PROGRAMACION_PT") == F.col("_fp_d"),
        "left",
    )
)

if has_emp:
    dim_emp = spark.table(f"{lh_gld_target}.{schema_gld}.dim_empresa").select("EMPRESA_KEY", "DESC_EMPRESA", "ORIGEN").dropDuplicates(["DESC_EMPRESA", "ORIGEN"]).alias("emp")
    df_joined = df_joined.join(
        dim_emp,
        (F.col("b.empresa_ejecutora") == F.col("emp.DESC_EMPRESA")) & (F.col("b.ORIGEN") == F.col("emp.ORIGEN")),
        "left",
    )
    emp_key_col = F.coalesce(F.col("emp.EMPRESA_KEY"), F.lit(-1)).cast("int")
else:
    emp_key_col = F.lit(-1).cast("int")

if has_ar:
    dim_ar = spark.table(f"{lh_gld_target}.{schema_gld}.dim_ar").select("AR_KEY", "COD_RIESGO").dropDuplicates(["COD_RIESGO"]).alias("dar")
    df_joined = (
        df_joined
        .join(
            df_ar_raw.select(F.col("parentlogid").alias("_ar_pid"), F.col("auto_increment_display").alias("_ar_cod")).dropDuplicates(["_ar_pid"]),
            F.col("b.ID_PERMISO") == F.col("_ar_pid"),
            "left",
        )
        .join(dim_ar, F.col("_ar_cod") == F.col("dar.COD_RIESGO"), "left")
    )
    ar_key_col = F.coalesce(F.col("dar.AR_KEY"), F.lit(-1)).cast("int")
else:
    ar_key_col = F.lit(-1).cast("int")

# 3. Proyección final (Paridad Funcional Homóloga con vm_permiso / rv_syn_dmpd5_permiso_v)
df_fact = (
    df_joined
    .select(
        F.row_number().over(Window.orderBy("b.ID_PERMISO")).cast("int").alias("PT_KEY"),
        F.col("b.ID_PERMISO").alias("ID_PERMISO"),
        F.coalesce(F.col("area.AREA_KEY"), F.lit(-1)).cast("int").alias("AREA_KEY"),
        F.coalesce(F.col("tipo.TIPO_KEY"), F.lit(-1)).cast("int").alias("TIPO_KEY"),
        F.coalesce(F.col("est.ESTADO_KEY"), F.lit(-1)).cast("int").alias("ESTADO_KEY"),
        emp_key_col.alias("EMPRESA_KEY"),
        F.coalesce(F.col("usr.USUARIO_KEY"), F.lit(-1)).cast("int").alias("USUARIO_KEY"),
        ar_key_col.alias("AR_KEY"),
        F.coalesce(F.col("_fc_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_CREA"),
        F.coalesce(F.col("_fp_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_PROGRAMACION_PT"),
        F.coalesce(F.col("_fi_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_COMIENZO"),
        F.coalesce(F.col("_ff_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_FINALIZACION"),
        F.col("b.description").cast("string").alias("DESC_PERMISO"),
        F.coalesce(F.col("b.especialidades"), F.lit("No identificada")).cast("string").alias("ESPECIALIDAD"),
        F.col("b.max_duration").cast("double").alias("DURACION"),
        F.coalesce(F.col("b.no_ejecutantes").cast("int"), F.lit(0)).alias("NO_EJECUTANTES"),
        F.col("b.work_status").cast("string").alias("COMPLETE_WORK"),
        F.col("b.x_coordinate").cast("string").alias("LONGITUD"),
        F.col("b.y_coordinate").cast("string").alias("LATITUD"),
        F.coalesce(F.col("_obs_txt"), F.lit("SIN INFORMACION")).cast("string").alias("OBSERVACIONES"),
        F.col("b.risk_assessment").cast("string").alias("EVALUACION_RIESGO"),
        F.col("b.ORIGEN").alias("ORIGEN"),
        F.lit(1).cast("int").alias("TOTAL_PERMISOS_TRABAJO"),
        F.lit(0).cast("int").alias("TOTAL_PERMISOS_CRITICOS"),
        F.when(F.lower(F.col("b.emergent_permit").cast("string")) == "true", F.lit(1)).otherwise(F.lit(0)).cast("int").alias("TOTAL_PERMISOS_EMERGENTES"),
        F.coalesce(F.col("b.no_ejecutantes").cast("int"), F.lit(0)).alias("TOTAL_PERMISOS_EJECUTANTES"),
        F.col("b.permit_no").cast("string").alias("NUMERO_PERMISO"),
        F.col("b.FECHA_CREA").alias("FECHA_CREA"),
        F.col("b.FECHA_PROGRAMACION_PT").alias("FECHA_PROGRAMACION_PT"),
        F.col("b.FECHA_COMIENZO").alias("FECHA_COMIENZO"),
        F.col("b.FECHA_FINALIZACION").alias("FECHA_FINALIZACION"),
        F.current_timestamp().alias("fecha_creacion"),
        F.current_timestamp().alias("fecha_actualizacion"),
        F.lit(nombre_proceso).alias("nombre_proceso"),
    )
)

df_fact.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.th_permiso")
df_fact.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.vm_permiso")
print(f"[OK] th_permiso y vm_permiso actualizadas: {df_fact.count()} registros")
'''


TH_AISLAMIENTO_CODE = '''from pyspark.sql import functions as F, Window

df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.cow_isolations").alias("ais")
dim_tipo = spark.table(f"{lh_gld_target}.{schema_gld}.dim_tipo_ais").alias("tipo")
dim_area = spark.table(f"{lh_gld_target}.{schema_gld}.dim_area").alias("area")
dim_emp = spark.table(f"{lh_gld_target}.{schema_gld}.dim_empresa").alias("emp")
dim_usr = spark.table(f"{lh_gld_target}.{schema_gld}.dim_usuario").alias("usr")
dim_est = spark.table(f"{lh_gld_target}.{schema_gld}.dim_estado_ais").alias("est")
dim_fecha = spark.table(f"{lh_gld_target}.{schema_gld}.dim_fecha")
th_perm = spark.table(f"{lh_gld_target}.{schema_gld}.th_permiso").select("PT_KEY", "ID_PERMISO").dropDuplicates(["ID_PERMISO"]).alias("pt")

df_base = (
    df_raw
    .withColumn("ID_AIS", F.coalesce(F.col("ais.logid").cast("string"), F.lit("-1")))
    .withColumn("FECHA_CREA", F.to_date(F.col("ais.logdatetime")))
    .withColumn("FECHA_COMIENZO", F.to_date(F.col("ais.start_date")))
    .withColumn("FECHA_FINALIZACION", F.to_date(F.col("ais.end_date")))
    .withColumn("FECHA_VAL_DESDE", F.to_date(F.col("ais.valid_start")))
    .withColumn("FECHA_VAL_HASTA", F.to_date(F.col("ais.valid_end")))
    .withColumn("FECHA_ULT_MOD", F.to_date(F.col("ais.last_modification")))
    .withColumn("ORIGEN", F.lit(origen))
)

df_joined = (
    df_base.alias("b")
    .join(
        dim_tipo.select("TIPO_KEY", "DESC_TIPO", "ORIGEN").dropDuplicates(["DESC_TIPO", "ORIGEN"]).alias("tipo"),
        (F.col("b.isolation_type") == F.col("tipo.DESC_TIPO")) & (F.col("b.ORIGEN") == F.col("tipo.ORIGEN")),
        "left",
    )
    .join(
        dim_area.select("AREA_KEY", "COD_AREA_3", "ORIGEN").dropDuplicates(["COD_AREA_3", "ORIGEN"]).alias("area"),
        (F.col("b.area3") == F.col("area.COD_AREA_3")) & (F.col("b.ORIGEN") == F.col("area.ORIGEN")),
        "left",
    )
    .join(
        dim_emp.select("EMPRESA_KEY", "DESC_EMPRESA", "ORIGEN").dropDuplicates(["DESC_EMPRESA", "ORIGEN"]).alias("emp"),
        (F.col("b.empresa_ejecutora") == F.col("emp.DESC_EMPRESA")) & (F.col("b.ORIGEN") == F.col("emp.ORIGEN")),
        "left",
    )
    .join(
        dim_usr.select("USUARIO_KEY", "COD_USUARIO", "ORIGEN").dropDuplicates(["COD_USUARIO", "ORIGEN"]).alias("usr"),
        (F.col("b.created_by") == F.col("usr.COD_USUARIO")) & (F.col("b.ORIGEN") == F.col("usr.ORIGEN")),
        "left",
    )
    .join(
        dim_est.select("ESTADO_KEY", "DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN").dropDuplicates(["DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN"]).alias("est"),
        (F.coalesce(F.col("b.status"), F.lit("")) == F.coalesce(F.col("est.DESC_ESTADO"), F.lit("")))
        & (F.coalesce(F.col("b.sub_status"), F.lit("")) == F.coalesce(F.col("est.DESC_SUBESTADO"), F.lit("")))
        & (F.col("b.ORIGEN") == F.col("est.ORIGEN")),
        "left",
    )
    .join(th_perm, F.col("b.related_permits") == F.col("pt.ID_PERMISO"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_fc_d"), F.col("FECHA_KEY").alias("_fc_k")), F.col("b.FECHA_CREA") == F.col("_fc_d"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_fvd_d"), F.col("FECHA_KEY").alias("_fvd_k")), F.col("b.FECHA_VAL_DESDE") == F.col("_fvd_d"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_fvh_d"), F.col("FECHA_KEY").alias("_fvh_k")), F.col("b.FECHA_VAL_HASTA") == F.col("_fvh_d"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_fi_d"), F.col("FECHA_KEY").alias("_fi_k")), F.col("b.FECHA_COMIENZO") == F.col("_fi_d"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_ff_d"), F.col("FECHA_KEY").alias("_ff_k")), F.col("b.FECHA_FINALIZACION") == F.col("_ff_d"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_fm_d"), F.col("FECHA_KEY").alias("_fm_k")), F.col("b.FECHA_ULT_MOD") == F.col("_fm_d"), "left")
)

df_fact = (
    df_joined.select(
        F.row_number().over(Window.orderBy("b.ID_AIS")).cast("int").alias("AIS_KEY"),
        F.col("b.ID_AIS").alias("ID_AIS"),
        F.coalesce(F.col("tipo.TIPO_KEY"), F.lit(-1)).cast("int").alias("TIPO_KEY"),
        F.coalesce(F.col("area.AREA_KEY"), F.lit(-1)).cast("int").alias("AREA_KEY"),
        F.coalesce(F.col("emp.EMPRESA_KEY"), F.lit(-1)).cast("int").alias("EMPRESA_KEY"),
        F.coalesce(F.col("usr.USUARIO_KEY"), F.lit(-1)).cast("int").alias("USUARIO_KEY"),
        F.coalesce(F.col("est.ESTADO_KEY"), F.lit(-1)).cast("int").alias("ESTADO_KEY"),
        F.col("b.description").cast("string").alias("DESCRIPCION"),
        F.lit("SIN INFORMACION").alias("OBSERVACIONES"),
        F.coalesce(F.col("_fc_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_CREA"),
        F.coalesce(F.col("_fvd_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_VAL_DESDE"),
        F.coalesce(F.col("_fvh_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_VAL_HASTA"),
        F.coalesce(F.col("_fi_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_COMIENZO"),
        F.coalesce(F.col("_ff_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_FINALIZACION"),
        F.coalesce(F.col("_fm_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_ULT_MODIFICACION"),
        F.coalesce(F.col("pt.PT_KEY"), F.lit(-1)).cast("int").alias("PT_KEY"),
        F.col("b.ORIGEN").alias("ORIGEN"),
        F.lit(1).cast("int").alias("TOTAL_AISLAMIENTOS"),
        F.col("b.last_modification").cast("timestamp").alias("ULTIMA_MODIFICACION"),
        F.lit(1).cast("bigint").alias("cb"),
        F.col("b.FECHA_CREA").alias("FECHA_CREA"),
        F.col("b.FECHA_VAL_DESDE").alias("FECHA_VAL_DESDE"),
        F.col("b.FECHA_VAL_HASTA").alias("FECHA_VAL_HASTA"),
        F.col("b.FECHA_COMIENZO").alias("FECHA_COMIENZO"),
        F.col("b.FECHA_FINALIZACION").alias("FECHA_FINALIZACION"),
        F.col("b.last_modification").cast("timestamp").alias("FECHA_CAMBIO_ESTADO"),
        F.col("b.isolation_no").cast("string").alias("NUMERO_AISLAMIENTO"),
        F.col("b.FECHA_ULT_MOD").alias("FECHA_ULT_MODIFICACION"),
        F.current_timestamp().alias("fecha_creacion"),
        F.current_timestamp().alias("fecha_actualizacion"),
        F.lit(nombre_proceso).alias("nombre_proceso"),
    )
)

df_fact.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.th_aislamiento")
df_fact.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.vm_aislamiento")
print(f"[OK] th_aislamiento y vm_aislamiento actualizadas: {df_fact.count()} registros")
'''


TH_CERTIFICADO_CODE = '''from pyspark.sql import functions as F, Window

df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.cow_certificates").alias("cer")
dim_tipo = spark.table(f"{lh_gld_target}.{schema_gld}.dim_tipo_cer").alias("tipo")
dim_area = spark.table(f"{lh_gld_target}.{schema_gld}.dim_area").alias("area")
dim_emp = spark.table(f"{lh_gld_target}.{schema_gld}.dim_empresa").alias("emp")
dim_usr = spark.table(f"{lh_gld_target}.{schema_gld}.dim_usuario").alias("usr")
dim_est = spark.table(f"{lh_gld_target}.{schema_gld}.dim_estado_cer").alias("est")
dim_fecha = spark.table(f"{lh_gld_target}.{schema_gld}.dim_fecha")
th_perm = spark.table(f"{lh_gld_target}.{schema_gld}.th_permiso").select("PT_KEY", "ID_PERMISO").dropDuplicates(["ID_PERMISO"]).alias("pt")

df_base = (
    df_raw
    .withColumn("ID_CER", F.coalesce(F.col("cer.logid").cast("string"), F.lit("-1")))
    .withColumn("FECHA_CREA", F.to_date(F.col("cer.logdatetime")))
    .withColumn("FECHA_VAL_DESDE", F.to_date(F.col("cer.valid_start")) if "valid_start" in df_raw.columns else F.lit(None).cast("date"))
    .withColumn("FECHA_VAL_HASTA", F.to_date(F.col("cer.valid_end")) if "valid_end" in df_raw.columns else F.lit(None).cast("date"))
    .withColumn("FECHA_COMIENZO", F.to_date(F.col("cer.start_date")) if "start_date" in df_raw.columns else F.lit(None).cast("date"))
    .withColumn("FECHA_FINALIZACION", F.to_date(F.col("cer.end_date")) if "end_date" in df_raw.columns else F.lit(None).cast("date"))
    .withColumn("ORIGEN", F.lit(origen))
)

emp_src_col = F.col("b.empresa_ejecutora") if "empresa_ejecutora" in df_raw.columns else F.lit(None).cast("string")
cer_type_col = F.col("b.certificate_type") if "certificate_type" in df_raw.columns else F.lit(None).cast("string")

df_joined = (
    df_base.alias("b")
    .join(dim_tipo.select("TIPO_KEY", "DESC_TIPO", "ORIGEN").dropDuplicates(["DESC_TIPO", "ORIGEN"]).alias("tipo"), (cer_type_col == F.col("tipo.DESC_TIPO")) & (F.col("b.ORIGEN") == F.col("tipo.ORIGEN")), "left")
    .join(dim_area.select("AREA_KEY", "COD_AREA_3", "ORIGEN").dropDuplicates(["COD_AREA_3", "ORIGEN"]).alias("area"), (F.col("b.area3") == F.col("area.COD_AREA_3")) & (F.col("b.ORIGEN") == F.col("area.ORIGEN")), "left")
    .join(dim_emp.select("EMPRESA_KEY", "DESC_EMPRESA", "ORIGEN").dropDuplicates(["DESC_EMPRESA", "ORIGEN"]).alias("emp"), (emp_src_col == F.col("emp.DESC_EMPRESA")) & (F.col("b.ORIGEN") == F.col("emp.ORIGEN")), "left")
    .join(dim_usr.select("USUARIO_KEY", "COD_USUARIO", "ORIGEN").dropDuplicates(["COD_USUARIO", "ORIGEN"]).alias("usr"), (F.col("b.created_by") == F.col("usr.COD_USUARIO")) & (F.col("b.ORIGEN") == F.col("usr.ORIGEN")), "left")
    .join(dim_est.select("ESTADO_KEY", "DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN").dropDuplicates(["DESC_ESTADO", "DESC_SUBESTADO", "ORIGEN"]).alias("est"), (F.coalesce(F.col("b.status"), F.lit("")) == F.coalesce(F.col("est.DESC_ESTADO"), F.lit(""))) & (F.coalesce(F.col("b.sub_status"), F.lit("")) == F.coalesce(F.col("est.DESC_SUBESTADO"), F.lit(""))) & (F.col("b.ORIGEN") == F.col("est.ORIGEN")), "left")
    .join(th_perm, F.col("b.related_permits") == F.col("pt.ID_PERMISO"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_fc_d"), F.col("FECHA_KEY").alias("_fc_k")), F.col("b.FECHA_CREA") == F.col("_fc_d"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_fvd_d"), F.col("FECHA_KEY").alias("_fvd_k")), F.col("b.FECHA_VAL_DESDE") == F.col("_fvd_d"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_fvh_d"), F.col("FECHA_KEY").alias("_fvh_k")), F.col("b.FECHA_VAL_HASTA") == F.col("_fvh_d"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_fi_d"), F.col("FECHA_KEY").alias("_fi_k")), F.col("b.FECHA_COMIENZO") == F.col("_fi_d"), "left")
    .join(dim_fecha.select(F.col("FECHA").alias("_ff_d"), F.col("FECHA_KEY").alias("_ff_k")), F.col("b.FECHA_FINALIZACION") == F.col("_ff_d"), "left")
)

df_fact = df_joined.select(
    F.row_number().over(Window.orderBy("b.ID_CER")).cast("int").alias("CER_KEY"),
    F.col("b.ID_CER").alias("ID_CER"),
    F.coalesce(F.col("tipo.TIPO_KEY"), F.lit(-1)).cast("int").alias("TIPO_KEY"),
    F.coalesce(F.col("area.AREA_KEY"), F.lit(-1)).cast("int").alias("AREA_KEY"),
    F.coalesce(F.col("emp.EMPRESA_KEY"), F.lit(-1)).cast("int").alias("EMPRESA_KEY"),
    F.coalesce(F.col("usr.USUARIO_KEY"), F.lit(-1)).cast("int").alias("USUARIO_KEY"),
    F.coalesce(F.col("est.ESTADO_KEY"), F.lit(-1)).cast("int").alias("ESTADO_KEY"),
    F.col("b.description").cast("string").alias("DESCRIPCION"),
    F.lit("SIN INFORMACION").cast("string").alias("OBSERVACIONES"),
    F.coalesce(F.col("_fc_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_CREA"),
    F.coalesce(F.col("_fvd_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_VAL_DESDE"),
    F.coalesce(F.col("_fvh_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_VAL_HASTA"),
    F.coalesce(F.col("_fi_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_COMIENZO"),
    F.coalesce(F.col("_ff_k"), F.lit(19000101)).cast("int").alias("FECHA_KEY_FINALIZACION"),
    F.coalesce(F.col("pt.PT_KEY"), F.lit(-1)).cast("int").alias("PT_KEY"),
    F.col("b.ORIGEN").alias("ORIGEN"),
    F.lit(1).cast("int").alias("TOTAL_CERTIFICADOS"),
    F.col("b.FECHA_CREA").alias("FECHA_CREA"),
    F.col("b.FECHA_VAL_DESDE").alias("FECHA_VAL_DESDE"),
    F.col("b.FECHA_VAL_HASTA").alias("FECHA_VAL_HASTA"),
    F.col("b.FECHA_COMIENZO").alias("FECHA_COMIENZO"),
    F.col("b.FECHA_FINALIZACION").alias("FECHA_FINALIZACION"),
    F.col("b.certificate_no").cast("string").alias("NUMERO_CERTIFICADO"),
    F.current_timestamp().alias("fecha_creacion"),
    F.current_timestamp().alias("fecha_actualizacion"),
    F.lit(nombre_proceso).alias("nombre_proceso"),
)

df_fact.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.th_certificado")
df_fact.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.vm_certificado")
print(f"[OK] th_certificado y vm_certificado actualizadas: {df_fact.count()} registros")
'''

AUX_REF_PT_AIS_CODE = '''from pyspark.sql import functions as F

df_src = spark.table(f"{lh_gld_target}.{schema_gld}.th_aislamiento")
df_out = (
    df_src.select("PT_KEY", "AIS_KEY", "ORIGEN")
    .dropDuplicates(["PT_KEY", "AIS_KEY", "ORIGEN"])
    .withColumn("cb", F.lit(1).cast("bigint"))
    .withColumn("fecha_creacion", F.current_timestamp())
    .withColumn("fecha_actualizacion", F.current_timestamp())
    .withColumn("nombre_proceso", F.lit(nombre_proceso))
)
df_out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.aux_ref_pt_ais")
df_out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.vm_aux_ref_pt_ais")
print(f"[OK] vm_aux_ref_pt_ais actualizada: {df_out.count()} registros")
'''

AUX_REF_PT_CER_CODE = '''from pyspark.sql import functions as F

df_src = spark.table(f"{lh_gld_target}.{schema_gld}.th_certificado")
df_out = (
    df_src.select("PT_KEY", "CER_KEY", "ORIGEN")
    .dropDuplicates(["PT_KEY", "CER_KEY", "ORIGEN"])
    .withColumn("cb", F.lit(1).cast("bigint"))
    .withColumn("fecha_creacion", F.current_timestamp())
    .withColumn("fecha_actualizacion", F.current_timestamp())
    .withColumn("nombre_proceso", F.lit(nombre_proceso))
)
df_out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.aux_ref_pt_cer")
df_out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.vm_ref_pt_cer")
print(f"[OK] vm_ref_pt_cer actualizada: {df_out.count()} registros")
'''

DIM_PERMISOS_HIJOS_CODE = '''from pyspark.sql import functions as F, Window

df_raw = spark.table(f"{lh_slv_source}.{schema_slv}.permisos_hijo").alias("ph")
th_perm = spark.table(f"{lh_gld_target}.{schema_gld}.th_permiso").select("PT_KEY", "ID_PERMISO").dropDuplicates(["ID_PERMISO"]).alias("pt")

df_out = (
    df_raw.join(th_perm, F.col("ph.logid_padre") == F.col("pt.ID_PERMISO"), "left")
    .select(
        F.row_number().over(Window.orderBy("ph.logid_hijo")).cast("int").alias("PERMISO_KEY_HIJO"),
        F.col("ph.logid_hijo").cast("string").alias("PERMISO_ID_HIJO"),
        F.coalesce(F.col("pt.PT_KEY"), F.lit(-1)).cast("int").alias("PERMISO_KEY"),
        F.col("ph.logid_padre").cast("string").alias("PERMISO_ID"),
        F.col("ph.auto_increment_display_padre").cast("string").alias("AUTO_INCREMENT_DISPLAY_PADRE"),
        F.col("ph.auto_increment_number_padre").cast("string").alias("AUTO_INCREMENT_NUMBER_PADRE"),
        F.col("ph.auto_increment_prefix_padre").cast("string").alias("AUTO_INCREMENT_PREFIX_PADRE"),
        F.col("ph.document_no_hijo").cast("string").alias("DOCUMENT_NO_HIJO"),
        F.col("ph.auto_increment_display_hijo").cast("string").alias("AUTO_INCREMENT_DISPLAY_HIJO"),
        F.col("ph.status_hijo").cast("string").alias("STATUS_HIJO"),
        F.col("ph.document_type_hijo").cast("string").alias("DOCUMENT_TYPE_HIJO"),
        F.col("ph.auto_increment_number_hijo").cast("string").alias("AUTO_INCREMENT_NUMBER_HIJO"),
        F.col("ph.cantidad_hijos").cast("int").alias("CANTIDAD_HIJOS"),
        F.lit(origen).alias("ORIGEN"),
        F.lit(1).cast("bigint").alias("cb"),
        F.current_timestamp().alias("fecha_creacion"),
        F.current_timestamp().alias("fecha_actualizacion"),
        F.lit(nombre_proceso).alias("nombre_proceso"),
    )
)
df_out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.dim_permiso_hijo")
df_out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.vm_permiso_hijo")
print(f"[OK] vm_permiso_hijo actualizada: {df_out.count()} registros")
'''

DIM_HISTORICO_PT_CODE = '''from pyspark.sql import functions as F

df_aud = spark.table(f"{lh_slv_source}.{schema_slv}.cow_permits_auditlog")
df_obs = spark.table(f"{lh_slv_source}.{schema_slv}.observaciones_suspendidos")
th_perm = spark.table(f"{lh_gld_target}.{schema_gld}.th_permiso").select("PT_KEY", "ID_PERMISO").dropDuplicates(["ID_PERMISO"])

# Pivote de fechas por estado desde cow_permits_auditlog
df_piv = (
    df_aud.groupBy(F.col("logid_rowid").cast("string").alias("PERMISO_ID"))
    .agg(
        F.min(F.when(F.col("status_audit").contains("Requested"), F.col("audit_time"))).alias("SOLICITADO"),
        F.min(F.when(F.col("status_audit").contains("pending_approval"), F.col("audit_time"))).alias("PENDIENTE_AUTORIZACION"),
        F.min(F.when(F.col("status_audit").contains("Approved"), F.col("audit_time"))).alias("AUTORIZADO"),
        F.min(F.when(F.col("status_audit").contains("Expired"), F.col("audit_time"))).alias("VENCIDO"),
        F.min(F.when(F.col("status_audit").contains("Issued"), F.col("audit_time"))).alias("EMITIDO"),
        F.min(F.when(F.col("status_audit").contains("Live"), F.col("audit_time"))).alias("EN_EJECUCION"),
        F.min(F.when(F.col("status_audit").contains("Suspended"), F.col("audit_time"))).alias("SUSPENDIDO"),
        F.min(F.when(F.col("status_audit").contains("pending_emisor"), F.col("audit_time"))).alias("PENDIENTE_DE_EMISION"),
        F.min(F.when(F.col("status_audit").contains("Complete"), F.col("audit_time"))).alias("COMPLETO"),
        F.min(F.when(F.col("status_audit").contains("Job Complete"), F.col("audit_time"))).alias("TRABAJO_COMPLETO"),
        F.min(F.when(F.col("status_audit").contains("authorized_pt_af"), F.col("audit_time"))).alias("AUTORIZADOPTAF"),
    )
)

df_out = (
    df_piv.alias("p")
    .join(th_perm.alias("pt"), F.col("p.PERMISO_ID") == F.col("pt.ID_PERMISO"), "inner")
    .join(df_obs.dropDuplicates(["logid_rowid"]).alias("o"), F.col("p.PERMISO_ID") == F.col("o.logid_rowid"), "left")
    .select(
        F.col("pt.PT_KEY").cast("int").alias("PERMISO_KEY"),
        F.col("p.PERMISO_ID"),
        F.coalesce(F.date_format("SOLICITADO", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("SOLICITADO_FECHA_KEY"),
        F.coalesce(F.date_format("PENDIENTE_AUTORIZACION", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("PENDIENTE_AUTORIZACION_FECHA_KEY"),
        F.coalesce(F.date_format("AUTORIZADO", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("AUTORIZADO_FECHA_KEY"),
        F.coalesce(F.date_format("VENCIDO", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("VENCIDO_FECHA_KEY"),
        F.coalesce(F.date_format("EMITIDO", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("EMITIDO_FECHA_KEY"),
        F.coalesce(F.date_format("EN_EJECUCION", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("EN_EJECUCION_FECHA_KEY"),
        F.lit(19000101).cast("int").alias("FUERA_DE_TIEMPO_FECHA_KEY"),
        F.coalesce(F.date_format("SUSPENDIDO", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("SUSPENDIDO_FECHA_KEY"),
        F.coalesce(F.date_format("PENDIENTE_DE_EMISION", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("PENDIENTE_DE_EMISION_FECHA_KEY"),
        F.coalesce(F.date_format("COMPLETO", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("COMPLETO_FECHA_KEY"),
        F.coalesce(F.date_format("TRABAJO_COMPLETO", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("TRABAJO_COMPLETO_FECHA_KEY"),
        F.coalesce(F.date_format("AUTORIZADOPTAF", "yyyyMMdd").cast("int"), F.lit(19000101)).alias("AUTORIZADO_PT_AF_FECHA_KEY"),
        F.col("SOLICITADO").alias("SOLICITADO_DTM"),
        F.col("PENDIENTE_AUTORIZACION").alias("PENDIENTE_AUTORIZACION_DTM"),
        F.col("AUTORIZADO").alias("AUTORIZADO_DTM"),
        F.col("VENCIDO").alias("VENCIDO_DTM"),
        F.col("EMITIDO").alias("EMITIDO_DTM"),
        F.col("EN_EJECUCION").alias("EN_EJECUCION_DTM"),
        F.lit(None).cast("timestamp").alias("FUERA_DE_TIEMPO_DTM"),
        F.col("SUSPENDIDO").alias("SUSPENDIDO_DTM"),
        F.col("PENDIENTE_DE_EMISION").alias("PENDIENTE_DE_EMISION_DTM"),
        F.col("COMPLETO").alias("COMPLETO_DTM"),
        F.col("TRABAJO_COMPLETO").alias("TRABAJO_COMPLETO_DTM"),
        F.col("AUTORIZADOPTAF").alias("AUTORIZADO_PT_AF_DTM"),
        F.col("o.audit_msg").cast("string").alias("OSERVACION_SUSPENDIDO"),
        F.lit(origen).alias("ORIGEN"),
        F.lit(1).cast("bigint").alias("cb"),
        F.current_timestamp().alias("fecha_creacion"),
        F.current_timestamp().alias("fecha_actualizacion"),
        F.lit(nombre_proceso).alias("nombre_proceso"),
    )
)
df_out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.dim_historico_pt")
df_out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.vm_historico_pt")

# Vista derivada v_permiso_estado_fecha (unpivot de estados/fechas)
df_pef = (
    df_aud.select(
        F.col("logid_rowid").cast("string").alias("PERMISO_ID"),
        F.col("status_audit").cast("string").alias("ESTADO"),
        F.col("audit_time").cast("timestamp").alias("FECHA"),
        F.lit(origen).alias("ORIGEN"),
    ).dropDuplicates(["PERMISO_ID", "ESTADO", "FECHA"])
)
df_pef.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.v_permiso_estado_fecha")
print(f"[OK] vm_historico_pt ({df_out.count()}) y v_permiso_estado_fecha ({df_pef.count()}) actualizadas")
'''

DIM_CAMBIOS_ESTADO_CODE = '''from pyspark.sql import functions as F

df_est = spark.table(f"{lh_slv_source}.{schema_slv}.estados").alias("e")
th_perm = spark.table(f"{lh_gld_target}.{schema_gld}.th_permiso").alias("pt")
dim_usr = spark.table(f"{lh_gld_target}.{schema_gld}.dim_usuario").select("USUARIO_KEY", "COD_USUARIO").dropDuplicates(["COD_USUARIO"]).alias("u")
dim_tipo = spark.table(f"{lh_gld_target}.{schema_gld}.dim_tipo_pt").select("TIPO_KEY", "DESC_TIPO").dropDuplicates(["TIPO_KEY"]).alias("tp")
dim_area = spark.table(f"{lh_gld_target}.{schema_gld}.dim_area").select("AREA_KEY", "DESC_AREA_1", "DESC_AREA_2", "DESC_AREA_3").dropDuplicates(["AREA_KEY"]).alias("a")
dim_emp = spark.table(f"{lh_gld_target}.{schema_gld}.dim_empresa").select("EMPRESA_KEY", "DESC_EMPRESA").dropDuplicates(["EMPRESA_KEY"]).alias("emp")

df_out = (
    df_est
    .join(th_perm, F.col("e.logid_rowid") == F.col("pt.ID_PERMISO"), "inner")
    .join(dim_usr, F.col("e.audit_user") == F.col("u.COD_USUARIO"), "left")
    .join(dim_tipo, F.col("pt.TIPO_KEY") == F.col("tp.TIPO_KEY"), "left")
    .join(dim_area, F.col("pt.AREA_KEY") == F.col("a.AREA_KEY"), "left")
    .join(dim_emp, F.col("pt.EMPRESA_KEY") == F.col("emp.EMPRESA_KEY"), "left")
    .select(
        F.col("pt.PT_KEY").cast("int").alias("PERMISO_KEY"),
        F.col("e.logid_rowid").cast("string").alias("PERMISO_ID"),
        F.coalesce(F.col("u.USUARIO_KEY"), F.lit(-1)).cast("int").alias("USUARIO_KEY"),
        F.col("e.status_audit").cast("string").alias("ESTADO"),
        F.col("e.orden_estado").cast("int").alias("ORDEN_ESTADO"),
        F.col("e.audit_time").cast("timestamp").alias("FECHA_ESTADO_DTM"),
        F.concat_ws("_", F.col("e.logid_rowid"), F.col("e.status_audit"), F.col("e.orden_estado")).alias("LLAVE_CAMBIOS_ESTADO"),
        F.lit(origen).alias("ORIGEN"),
        F.col("pt.NUMERO_PERMISO").cast("string").alias("NUMERO_PERMISO"),
        F.col("tp.DESC_TIPO").cast("string").alias("DESC_TIPO"),
        F.col("a.DESC_AREA_1").cast("string").alias("DESC_AREA_1"),
        F.col("a.DESC_AREA_2").cast("string").alias("DESC_AREA_2"),
        F.col("a.DESC_AREA_3").cast("string").alias("DESC_AREA_3"),
        F.col("emp.DESC_EMPRESA").cast("string").alias("DESC_EMPRESA"),
        F.current_timestamp().alias("fecha_creacion"),
        F.current_timestamp().alias("fecha_actualizacion"),
        F.lit(nombre_proceso).alias("nombre_proceso"),
    )
)
df_out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.dim_cambios_estado")
df_out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.v_cambios_estado")

# Tabla de auditoría v_fecha_proceso (reemplaza [aud].[FileOwners] de Synapse)
df_fp = spark.createDataFrame([(1,)], ["_id"]).select(F.current_timestamp().alias("FECHA_PROCESO"))
df_fp.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{lh_gld_target}.{schema_gld}.v_fecha_proceso")
print(f"[OK] v_cambios_estado ({df_out.count()}) y v_fecha_proceso actualizadas")
'''


def build_dm_pd5_runnable_notebooks(notebooks_dir: str) -> List[str]:
    nb_dir = Path(notebooks_dir)
    nb_dir.mkdir(parents=True, exist_ok=True)
    updated: List[str] = []

    for fname, df_name, dim_tbl, vm_tbl, logic_code in DIM_SPECS:
        md = f"# DM_PD5 — `{dim_tbl}` / `{vm_tbl}` (PySpark Gold)\n\nTraducción 1:1 del Dataflow ADF `{df_name}` (SCD Tipo 1 con HashKey SHA-256, llave sustituta y comodín `-1`)."
        params = f'''# PARAMETERS
lh_slv_source = "lh_gld_dm_pd5"
lh_gld_target = "lh_gld_dm_pd5"
schema_slv = "dbo"
schema_gld = "dbo"
origen = "PTWJ5"
nombre_proceso = "nb_gld_{df_name}"
'''
        nb = _make_ipynb([("markdown", md), ("code", params), ("code", SCD1_HELPER_CODE), ("code", logic_code)])
        out = nb_dir / fname
        out.write_text(json.dumps(nb, indent=2, ensure_ascii=False), encoding="utf-8")
        updated.append(str(out))

    extra_specs = [
        ("02_fact_nb_gld_df_adl_th_permiso.ipynb", "df_adl_th_permiso", "th_permiso / vm_permiso", TH_PERMISO_CODE),
        ("02_fact_nb_gld_df_adl_th_aislamientos.ipynb", "df_adl_th_aislamientos", "th_aislamiento / vm_aislamiento", TH_AISLAMIENTO_CODE),
        ("02_fact_nb_gld_df_adl_th_certificados.ipynb", "df_adl_th_certificados", "th_certificado / vm_certificado", TH_CERTIFICADO_CODE),
        ("03_aux_hist_nb_gld_df_adl_aux_ref_pt_ais.ipynb", "df_adl_aux_ref_pt_ais", "aux_ref_pt_ais / vm_aux_ref_pt_ais", AUX_REF_PT_AIS_CODE),
        ("03_aux_hist_nb_gld_df_adl_aux_ref_pt_cer.ipynb", "df_adl_aux_ref_pt_cer", "aux_ref_pt_cer / vm_ref_pt_cer", AUX_REF_PT_CER_CODE),
        ("03_aux_hist_nb_gld_df_adl_dim_permisos_hijos.ipynb", "df_adl_dim_permisos_hijos", "dim_permiso_hijo / vm_permiso_hijo", DIM_PERMISOS_HIJOS_CODE),
        ("03_aux_hist_nb_gld_df_adl_dim_historico_pt.ipynb", "df_adl_dim_historico_pt", "dim_historico_pt / vm_historico_pt / v_permiso_estado_fecha", DIM_HISTORICO_PT_CODE),
        ("03_aux_hist_nb_gld_df_adl_dim_cambios_estado.ipynb", "df_adl_dim_cambios_estado", "dim_cambios_estado / v_cambios_estado / v_fecha_proceso", DIM_CAMBIOS_ESTADO_CODE),
    ]

    for fname, df_name, tbl_desc, code_body in extra_specs:
        md = f"# DM_PD5 — `{tbl_desc}` (PySpark Gold)\n\nTraducción 1:1 del Dataflow ADF `{df_name}` (consume Silver vía OneLake Shortcuts en `lh_gld_dm_pd5`)."
        params = f'''# PARAMETERS
lh_slv_source = "lh_gld_dm_pd5"
lh_gld_target = "lh_gld_dm_pd5"
schema_slv = "dbo"
schema_gld = "dbo"
origen = "PTWJ5"
nombre_proceso = "nb_gld_{df_name}"
'''
        nb = _make_ipynb([("markdown", md), ("code", params), ("code", code_body)])
        out = nb_dir / fname
        out.write_text(json.dumps(nb, indent=2, ensure_ascii=False), encoding="utf-8")
        updated.append(str(out))

    # Validación sintáctica AST de TODAS las celdas Python de TODOS los notebooks en notebooks_dir
    for nb_file in sorted(nb_dir.glob("*.ipynb")):
        nb_obj = json.loads(nb_file.read_text(encoding="utf-8"))
        for idx, cell in enumerate(nb_obj.get("cells", [])):
            if cell.get("cell_type") == "code":
                code_src = "".join(cell.get("source", []))
                ast.parse(code_src, filename=f"{nb_file.name}:cell_{idx}")

    return updated


if __name__ == "__main__":
    files = build_dm_pd5_runnable_notebooks("output_artefactos/dm_pd5/gold/notebooks")
    print(f"[OK] {len(files)} notebooks PySpark ejecutables generados y validados con AST (0 errores de sintaxis).")
