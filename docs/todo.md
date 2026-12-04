# TODOs

- [ ] **Fix the candidato `suplementar` flag: it is never set, so supplementary races pool with regular ones in margins**
  - `clean_election` sets it with `eleicao.str.contains('suplem|nova')` after
    `clean_text_columns` has uppercased `eleicao`, so it never matches: all 974
    rows with SUPLEMENTAR in the name have 0, other rows NaN (found by HostEdu
    2026-12-04). The margin and elected/not-elected vote-threshold groupbys key
    on it, so a supplementary race is pooled with the regular race in the same
    district (269 rows 2008, 217 2012, 11 2014, 447 2016, 16 2020, 95 2024 by
    name match alone).
  - Names are free text ("MAJORITARIA CRICIUMA", "SUP DE ...", "AGUA BOA MG
    67A ZE", "CONQUISTA DOESTEMTMAR2017"), so a name regex misses many. Use
    TSE's election type (CD/NM_TIPO_ELEICAO, as `eleicao.py` does) where the
    raw files carry it; else treat any name other than the year's regular one
    as supplementary.
  - Changes margins/`elected` for other projects' RD samples: check consumers
    before rebuilding. The politico_id rule no longer uses the flag (9dc2b46).
  - created: 2026-12-04
- [ ] **Run poll_weighting + poll_operations at universe scale if a later analysis needs them**
  - dropped from the 2026-10-20 Panel-B universe run (not Panel-B levers:
    weighting is a robustness flag, operations is methodology QC). Both are
    unscaled and independent — rebuild their batch request JSONLs
    (`build --all` regenerates them) and submit; no rework to the others.
  - weighting matters only for the rare type-B override (income in
    variables_weighted AND an independent census/TSE target AND
    post_stratification_explicit); operations' mode field is the likely
    use (a regression control).
  - created: 2026-10-20
- [ ] **Recover the ~24 messy-format bairro polls if coverage fallback is insufficient**
  - 0.16% of bairro with non-15-digit setor codes / verbose
    perimeter-description quota tables; no extraction, documented gap.
    Currently fall back to poll_coverage / DS_DADO_MUNICIPIO. Only worth
    bespoke parsing if the coverage mechanism needs those specific polls.
  - created: 2026-10-20

## Deferred — only if we re-run frozen extractors

These universe-scaled extractors are frozen (see decisions.md "Frozen
universe-scaled extractors stay frozen for this paper"). Apply these fixes
ONLY on a deliberate re-run; they are not worth a re-run on their own.

- [ ] **poll_coverage v2 — apply no-LLM-counts / no-derivable-booleans**
  - `n_neighborhoods_or_districts` = len(neighborhoods_listed) → drop
  - `coverage_to_be_complemented` ≈ coverage_class==deferred_complement → drop
  - overlap among `coverage_field_substantive` / `rural_included` /
    `rural_excluded_explicitly` → consolidate/drop the derivable ones
  - created: 2026-10-20
- [ ] **poll_relatorio — enum-ify `Scenario.scenario_type`**
  - replace the free string with the canonical ScenarioType vocabulary
    (crosswalk in decisions.md "Scenario-type vocabulary …"); removes the
    drift risk in the only free-string scenario-type field.
  - created: 2026-10-20

- [ ] **Publish the 2024 poll relatório README alongside the mirrored artifacts**
  - source: `docs/reference/poll_relatorio_2024.md`
  - action: copy it to the external mirror next to
    `poll_relatorio_2024.parquet` and `poll_relatorio_cache.tar.zst`
    (rename to plain `README.md` at the destination).
  - while there: verify the mirrored `poll_relatorio_2024.parquet` and
    `poll_relatorio_cache.tar.zst` are up-to-date against
    `build/llm/`. If stale, refresh them (parquet copy is direct; the
    cache needs a `tar --use-compress-program='zstd -19 -T0' -cf …
    poll_relatorio/` pack first).
  - created: 2026-06-12

- [ ] **Poll-extraction quality audit — flag zero-only and over-100% sub-scenarios**
  - context: surfaced by the migration smoke test against the
    102-protocol pilot. 9% of espontaneo/estimulado sub-scenarios
    (grouped by `protocol×scenario_type×scenario_label`) deviate from
    100% by more than ±5pp. ~6 of those are *all-zero* sub-scenarios
    (`AL013622024`, `AL022112024`, `AL039272024`, `AL043902024`,
    `AL047572024`) where the LLM returned candidates with 0% — likely
    PDFs with low text extraction quality or unusual table layouts.
    The rest are 105-115% sums consistent with rounding artifacts in
    the source poll reports.
  - todo: write a small audit pass over `poll_relatorio_2024.parquet`:
    flag protocols whose primary estimulado sub-scenario sums to <50%
    or >120%; sample 20 of these against their PDFs; if a systematic
    prompt fix surfaces, revise `prompts/poll_relatorio_system.txt` and
    re-extract *only* the flagged protocols via `--reextract` against a
    protocol list, not the full corpus.
  - non-blocking — flagged entries are a small fraction and can be
    re-extracted incrementally.
  - created: 2026-06-01

- [ ] **Extend `candidato.csv` clean step to cover 2024**
  - context: `build/clean/candidato.csv` covers 1998–2022 in the base
    build. The 2024 cycle is needed by downstream candidate-join tasks.
    Promote the 2024 candidate files into the pipeline so the candidato
    table includes 2024.
  - blocker: the 2024 candidato raw needs to be staged under
    `$DATA_DIR/consulta_cand_2024/` (per-UF zips).
  - created: 2026-06-01

- [ ] **Retire the legacy TRE-diários processo cleaning path once its consumer is repointable**
  - notes: this pipeline's `processo.py` now covers the same TSE bulk
    processo data the legacy script cleans, but the two outputs are not
    drop-in-equivalent (classe transform, assunto1..4 split, dedup). See
    `docs/decisions.md` 2026-05-26 entry for the schema diff and the
    migration recipe.
  - created: 2026-05-26
