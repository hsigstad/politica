"""Coalition names of candidates, 2020 and 2024 (NM_COLIGACAO).

Output: build/clean/coalition_name.csv, one row per SQ_CANDIDATO:
year, estado, district (SG_UE), office, SQ_CANDIDATO, coalitionname, coalition.

INTENT: candidato.csv keeps only the coalition's party composition
  (DS_COMPOSICAO_COLIGACAO); candidato_politico.py reads NM_COLIGACAO but drops
  it. electoral-justice needs the name to attribute suits filed by a coalition
  ("COLIGACAO JUNTOS PELO POVO DE ...") to its mayoral candidate. A separate
  small output avoids rebuilding candidato.csv.
REASONING: reads the raw consulta_cand files (per-UF CSVs, loose or inside the
  year's zip) under DATA_DIR/TSE/{year}/consulta_cand/; only the columns
  needed. Placeholder names (#NULO#, #NE#) become empty. Join to candidato.csv
  on SQ_CANDIDATO.
ASSUMES: DATA_DIR (path.py) holds the TSE archive (host only, not the sandbox).
"""
import io
import os
import re
import zipfile
from glob import glob

import pandas as pd

import path

YEARS = [2020, 2024]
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
    for f in sorted(glob(os.path.join(root, "**", "*"), recursive=True)):
        name = os.path.basename(f)
        if re.search(r"_BR(ASIL)?\.csv$", name, re.I):
            continue          # national file duplicates the per-UF files
        if name.lower().endswith(".csv") and "consulta_cand" in name.lower():
            frames.append(_read(f))
        elif name.lower().endswith(".zip"):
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
    df = df.drop_duplicates("SQ_CANDIDATO")
    df.to_csv(OUT, index=False)
    print(f"Wrote {OUT}: {len(df):,} candidates")
    print(df.groupby(["year", "office"]).coalitionname.apply(lambda s: s.notna().mean())
          .round(3).to_string())


if __name__ == "__main__":
    main()
