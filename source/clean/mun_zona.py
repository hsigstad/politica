"""Electoral zone -> municipality crosswalk, all election years.

Output: build/clean/mun_zona.csv, one row per (year, estado, zona, municipio_id),
columns year, estado, zona, municipio, municipio_id. A zone covers one or more
municipalities (up to 8); a large city spans several zones.

INTENT: the single zone-municipality crosswalk for downstream projects
  (electoral-justice matches court cases, whose CNJ number gives the zone,
  to candidates of every municipality in that zone; it also derives zone
  seats from it).
REASONING: two TSE sources, both carrying zone and municipality:
  - votacao_candidato_munzona (votes by candidate x municipality x zone),
    raw under DATA_DIR/TSE/{year}/votacao_candidato_munzona/. Older files
    have no header and ship a variable-description.csv; newer ones have a
    header (SG_UF / NR_ZONA / CD_MUNICIPIO). The header is detected from the
    first line, not assumed from the year.
  - build/clean/votacao_secao_{year}.parquet (this pipeline, 2020 and 2024),
    used for years with no munzona raw on this machine.
  The previous version globbed DATA_DIR/elections/..., a path that no longer
  exists, so mun_zona.csv was not being built (2026-12-04).
ASSUMES: DATA_DIR from .env (path.py); raw files are only on machines that
  hold the TSE archive, so on others only the parquet years are written and
  the script says which years it found.
"""
import os
import re
from glob import glob

import pandas as pd

import path

OUT = "build/clean/mun_zona.csv"
MODERN = {"SG_UF": "estado", "ANO_ELEICAO": "year", "NR_ZONA": "zona",
          "NM_MUNICIPIO": "municipio", "CD_MUNICIPIO": "municipio_id"}
LEGACY = {"SIGLA_UF": "estado", "ANO_ELEICAO": "year", "NUMERO_ZONA": "zona",
          "NOME_MUNICIPIO": "municipio", "CODIGO_MUNICIPIO": "municipio_id"}
COLS = ["year", "estado", "zona", "municipio", "municipio_id"]


def read_munzona(infile):
    with open(infile, encoding="latin1") as f:
        first = f.readline()
    if "SG_UF" in first or "NR_ZONA" in first:
        df = pd.read_csv(infile, sep=";", encoding="latin1",
                         usecols=lambda c: c in MODERN, dtype=str)
        df = df.rename(columns=MODERN)
    else:
        names = pd.read_csv(os.path.join(os.path.dirname(infile),
                                         "variable-description.csv"),
                            sep=";")["variable"]
        df = pd.read_csv(infile, sep=";", encoding="latin1", names=names,
                         usecols=lambda c: c in LEGACY, dtype=str)
        df = df.rename(columns=LEGACY)
    return df.drop_duplicates()


def raw_years():
    files = sorted(glob(os.path.join(str(path.data_dir), "TSE", "*",
                                     "votacao_candidato_munzona",
                                     "votacao_candidato_munzona*")))
    files = [f for f in files if re.search(r"\.(csv|txt)$", f, re.I)
             and not re.search(r"_BR(ASIL)?\.", f, re.I)]
    if not files:
        return pd.DataFrame(columns=COLS)
    print(f"  {len(files)} munzona files under {path.data_dir}/TSE")
    return pd.concat(map(read_munzona, files), ignore_index=True)


def parquet_years(skip):
    out = []
    for f in sorted(glob("build/clean/votacao_secao_[0-9][0-9][0-9][0-9].parquet")):
        y = int(re.search(r"(\d{4})", os.path.basename(f)).group(1))
        if y in skip:
            continue
        d = pd.read_parquet(f, columns=["year", "estado", "zona", "municipio_id"])
        out.append(d.drop_duplicates())
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=COLS)


def main():
    raw = raw_years()
    for c in ["year", "zona", "municipio_id"]:
        raw[c] = pd.to_numeric(raw[c], errors="coerce")
    raw = raw.dropna(subset=["year", "zona", "municipio_id"])
    have = set(raw["year"].astype(int))
    sec = parquet_years(have)
    df = pd.concat([raw, sec], ignore_index=True)
    for c in ["year", "zona", "municipio_id"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64")
    # municipio name: fill parquet years from candidato.csv's names
    if df["municipio"].isna().any():
        nm = (pd.read_csv("build/clean/candidato.csv",
                          usecols=["municipio_id", "municipio"], low_memory=False)
              .dropna().drop_duplicates("municipio_id"))
        nm["municipio_id"] = pd.to_numeric(nm["municipio_id"], errors="coerce").astype("Int64")
        df = df.merge(nm.rename(columns={"municipio": "_nm"}), on="municipio_id",
                      how="left", validate="many_to_one")
        df["municipio"] = df["municipio"].fillna(df.pop("_nm"))
    df = (df.dropna(subset=["year", "zona", "municipio_id"])
          .drop_duplicates(["year", "estado", "zona", "municipio_id"])
          .sort_values(["year", "estado", "zona", "municipio_id"]))
    df[COLS].to_csv(OUT, index=False)
    by = df.groupby("year").agg(zones=("zona", "size"),
                                munis=("municipio_id", "nunique"))
    print(f"Wrote {OUT}: {len(df):,} rows")
    print(f"  raw munzona years: {sorted(have)}; from votacao_secao: "
          f"{sorted(set(by.index) - have)}")
    print(by.to_string())


if __name__ == "__main__":
    main()
