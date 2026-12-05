"""Coalition names of candidates, every election year (NM_COLIGACAO).

Output: build/clean/coalition_name.csv, one row per candidacy
(year, estado, district, SQ_CANDIDATO): year, estado, district (SG_UE),
office, SQ_CANDIDATO, coalitionname, coalition.

INTENT: candidato.csv keeps only the coalition's party composition
  (DS_COMPOSICAO_COLIGACAO); candidato_politico.py reads NM_COLIGACAO but drops
  it. electoral-justice needs the name to attribute suits filed by a coalition
  ("COLIGACAO JUNTOS PELO POVO DE ...") to its mayoral candidate. A separate
  small output avoids rebuilding candidato.csv.
REASONING: reads the raw consulta_cand files (per-UF CSVs, loose or inside the
  year's zip) under DATA_DIR/TSE/{year}/consulta_cand/; only the columns
  needed. Placeholder names (#NULO#, #NE#) become empty. SQ_CANDIDATO is
  reused across years, and up to 2008 it is local to the state/district, so
  the key is (year, estado, district, SQ_CANDIDATO) (2026-12-05; deduping on
  SQ_CANDIDATO alone across years dropped most of 2016 and all of 2004).
  Join to candidato.csv on year + estado + SQ_CANDIDATO (+ district before
  2012). A year's zip is read only if it has no loose per-UF CSVs (2016 has
  both, with the same rows).
ASSUMES: DATA_DIR (path.py) holds the TSE archive (host only, not the sandbox).
"""
import io
import os
import re
import zipfile
from glob import glob

import pandas as pd

import path

# Every election year with consulta_cand files (2026-12-05: was 2020/2024
# only; electoral-justice matches coalition plaintiffs in 2012-2024). Years
# without files are reported and skipped.
YEARS = list(range(1998, 2025, 2))
COLS = {"ANO_ELEICAO": "year", "SG_UF": "estado", "SG_UE": "district",
        "DS_CARGO": "office", "SQ_CANDIDATO": "SQ_CANDIDATO",
        "NM_COLIGACAO": "coalitionname", "DS_COMPOSICAO_COLIGACAO": "coalition"}
OUT = "build/clean/coalition_name.csv"


def _read(buf):
    return pd.read_csv(buf, sep=";", encoding="latin1", dtype=str,
                       usecols=lambda c: c in COLS)


def read_year(year):
    root = os.path.join(str(path.data_dir), "TSE", str(year), "consulta_cand")
    frames = []
    files = sorted(glob(os.path.join(root, "**", "*"), recursive=True))
    has_csv = any(os.path.basename(f).lower().endswith(".csv")
                  and "consulta_cand" in os.path.basename(f).lower() for f in files)
    for f in files:
        name = os.path.basename(f)
        if re.search(r"_BR(ASIL)?\.csv$", name, re.I):
            continue          # national file duplicates the per-UF files
        if name.lower().endswith(".csv") and "consulta_cand" in name.lower():
            frames.append(_read(f))
        elif name.lower().endswith(".zip") and not has_csv:
            with zipfile.ZipFile(f) as z:
                for m in z.namelist():
                    if (m.lower().endswith(".csv") and "consulta_cand" in m.lower()
                            and not re.search(r"_BR(ASIL)?\.csv$", m, re.I)):
                        frames.append(_read(io.BytesIO(z.read(m))))
    if not frames:
        print(f"  {year}: no consulta_cand files under {root}")
        return pd.DataFrame(columns=list(COLS.values()))
    df = pd.concat(frames, ignore_index=True).rename(columns=COLS)
    print(f"  {year}: {len(frames)} files, {len(df):,} rows")
    return df


def main():
    df = pd.concat([read_year(y) for y in YEARS], ignore_index=True)
    for c in ["coalitionname", "coalition"]:
        df.loc[df[c].fillna("").str.match(r"^#(NULO|NE)#?$"), c] = pd.NA
    key = ["year", "estado", "district", "SQ_CANDIDATO"]
    n0 = len(df)
    df = df.drop_duplicates()
    dup = df.duplicated(key, keep=False)
    if dup.any():
        print(f"  {int(dup.sum()):,} rows share a key with different values; keeping the first")
    df = df.drop_duplicates(key)
    print(f"  {n0:,} rows -> {len(df):,} candidacies")
    df.to_csv(OUT, index=False)
    print(f"Wrote {OUT}: {len(df):,} candidates")
    print(df.groupby(["year", "office"]).coalitionname.apply(lambda s: s.notna().mean())
          .round(3).to_string())


if __name__ == "__main__":
    main()
