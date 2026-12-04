"""Build the candidate registry (candidato.csv) + politician crosswalk
(politico.csv) from raw TSE consulta_cand + votacao_candidato_munzona.

INTENT: one clean candidacy table across all states × 1998-2024, keyed by
a stable politico_id (CPF, or 'T'+titulo when CPF is redacted).
REASONING: per (state, year) we collapse votes to one row per candidacy ×
round, merge in candidate metadata, then concat across all state-years.
ASSUMES: the `states` list holds each UF exactly once (a repeated entry
processes that state twice and emits exact-duplicate rows); raw TSE files
live under path.data_dir. candidato.csv is deduped before writing as a
safety net against that class of bug.
"""
import path
import pandas as pd
import numpy as np
import random
import os
import itertools
from glob import glob
from datetime import datetime
import diarios.clean as clean


def build_titulo_cpf_crosswalk():
    """Build titulo_eleitoral -> CPF mapping from years that have both."""
    print('Building titulo->CPF crosswalk from 1998-2022...')
    rows = []
    for year in [str(y) for y in range(1998, 2023, 2)]:
        pattern = os.path.join(path.data_dir, 'TSE', year, 'consulta_cand',
                               f'consulta_cand_{year}_*.csv')
        for f in glob(pattern):
            df = pd.read_csv(f, encoding='latin1', sep=';',
                             usecols=['NR_CPF_CANDIDATO', 'NR_TITULO_ELEITORAL_CANDIDATO'],
                             dtype=str)
            rows.append(df)
    xwalk = pd.concat(rows, ignore_index=True)
    xwalk = xwalk.rename(columns={
        'NR_TITULO_ELEITORAL_CANDIDATO': 'titulo',
        'NR_CPF_CANDIDATO': 'cpf_from_titulo',
    })
    xwalk['cpf_from_titulo'] = clean.clean_cpf(xwalk['cpf_from_titulo'])
    xwalk['titulo'] = xwalk['titulo'].str.zfill(12)
    xwalk = xwalk.dropna(subset=['cpf_from_titulo', 'titulo'])
    xwalk = xwalk.drop_duplicates('titulo')
    print(f'  Crosswalk: {len(xwalk)} unique titulo->CPF mappings')
    return xwalk


TITULO_CPF_XWALK = None


def main():
    random.seed(42)
    candidato_file = 'build/clean/candidato.csv'
    politico_file = 'build/clean/politico.csv'
    years = [
        '1996',
        '1998',
        '2000',
        '2002',
        '2004',
        '2006',
        '2008',
        '2010',
        '2012',
        '2014',
        '2016',
        '2018',
        '2020',
        '2022',
        '2024',
    ]  # 1994 excluded (older schema, no CPF). 1996 is included via TSE's modern
    # re-release of votacao_candidato_munzona (header .csv, modern column names,
    # real SQ_CANDIDATO) — same shape as the 2016+ files, so it flows through the
    # modern-format branches below. Needs the matching consulta_cand_1996 staged.
    states = [
        'AC',
        'SP',
        'RJ',
        'MG',
        'BA',
        'RS',
        'AL',
        'AM',
        'AP',
        'CE',
        'DF',
        'ES',
        'GO',
        'MA',
        'MS',
        'MT',
        'PA',
        'PB',
        'PE',
        'PI',
        'PR',
        'RN',
        'RO',
        'RR',
        'SC',
        'SE',
        'TO',
    ]  # NB: 'RS' is listed once above (after 'BA'); it must NOT be repeated
    # here — a duplicate entry processes RS twice and emits every RS
    # candidacy row twice (exact full-row duplicates).
    #years = ['2000']
    #states = ['AC', 'AL']
    years, states = multiply_cartesian(years, states)
    results = pd.concat(map(clean_election, states, years), sort=True)
    results['suplementar'] = supplementary_flag(results)
    # Build politico_id: CPF, else 'T'+titulo, else one id per candidacy
    # ('S<year>_<SQ_CANDIDATO>'). An id is not used if it appears in more
    # than one municipality or state in the same election: one person stands
    # in one place per election, so such an id is a placeholder TSE fills in
    # for unknown CPFs/titulos ("1", "T40", "T4", "373788215" on "NULO"
    # ballots, "99999999999") or a mistyped CPF shared by two people. Before
    # this rule those ids merged thousands of candidacies ("1": 1,215; "T40":
    # 1,136). A per-candidacy id cannot follow a person across elections,
    # but it never merges two people. Ids keep their existing formatting.
    # A CPF or titulo is also not used unless it looks like a real one (at
    # least 5 digits, not one digit repeated; real ones that lost leading
    # zeros keep 7+): this catches a placeholder that occurs only once or in
    # one place ("99999999999", titulo "-4.0" -> "T40" for two PE state
    # deputies in 2022). The per-candidacy id needs
    # a real candidacy (SQ_CANDIDATO > 0, known year): vote rows TSE could
    # not match to a candidate carry SQ_CANDIDATO -1 and are dropped.
    def plausible(ids):
        d = ids.str.replace(r'\.0$', '', regex=True).str.replace(r'\D', '', regex=True)
        repeated = d.str.fullmatch('|'.join(f'{i}+' for i in range(10))).fillna(False).astype(bool)
        return ids.where((d.str.len() >= 5) & ~repeated)
    cpf_str = plausible(results['cpf'].astype(str).where(results['cpf'].notna()))
    titulo_str = (results.get('titulo', pd.Series(index=results.index, dtype=str))
                  .astype(str).str.strip().str.replace(r'\D', '', regex=True))
    titulo_str = plausible(titulo_str.where(titulo_str != ''))

    # An election is a year x election name (DS_ELEICAO): a person can stand
    # in the regular election and in a supplementary one elsewhere in the
    # same year (CPF 11046260472, 2016: Porto Velho and Candeias do Jamari).
    # Supplementary names are free text, so the name, not the suplementar
    # flag, tells them apart. A blank name (candidacies without vote rows)
    # counts as the year's regular election, its most common name.
    election = results['eleicao'].fillna(results['year'].map(regular_election(results)))

    def one_place_per_election(ids):
        g = results.assign(_id=ids, _el=election).groupby(
            ['_id', 'year', '_el'], dropna=False)
        return ~((g['municipio_id'].transform('nunique') > 1)
                 | (g['estado'].transform('nunique') > 1))
    cpf_id = cpf_str.where(one_place_per_election(cpf_str))
    titulo_id = ('T' + titulo_str).where(lambda t: one_place_per_election(t))
    nodot = lambda x: x.astype(str).str.replace(r'\.0$', '', regex=True)
    per_candidacy = ('S' + nodot(results['year']) + '_' + nodot(results['SQ_CANDIDATO'])
                     ).where((pd.to_numeric(results['SQ_CANDIDATO'], errors='coerce') > 0)
                             & results['year'].notna())
    politico_id = cpf_id.fillna(titulo_id).fillna(per_candidacy)
    results['politico_id'] = politico_id
    results = results.query('politico_id.notnull()')
    cols = {
        'politico_id',
        'cpf',
        'titulo',
        'politico',
        'race',
        'nationality',
        'birthdate',
        'gender',
        'birth_municipio_id',
        'birth_municipio',
        'birth_estado_id',
        'birth_estado',
    }.intersection(results.columns)
    politico = results.drop_duplicates(subset='politico_id').loc[:, list(cols)]
    cols = {
        'eleicao',
        'politico_id',
        'cpf',
        'titulo',
        'year',
        'suplementar',
        'estado',
        'estado_id',
        'municipio',
        'municipio_id',
        'office',
        'round',
        'status',
        'party',
        'votes',
        'elected',
        'electeddummy',
        'margin',
        'rank',
        'close',
        'coalition',
        'campaignexpenditure',
        'education',
        'marital_status',
        'occupation',
        'nome_urna',
        'NUMERO_CAND',
        'SQ_CANDIDATO',
    }.intersection(results.columns)
    candidato = results.loc[:, list(cols)]
    candidato['ibge7'] = clean.transform(candidato['municipio_id'], 'municipio_id', 'ibge7')
    # Safety net: drop any exact-duplicate candidacy rows (e.g. from a state
    # accidentally processed twice). Full-row dedup keeps distinct rounds of a
    # runoff candidacy (they differ in round/votes) and removes only true copies.
    n_before = len(candidato)
    candidato = candidato.drop_duplicates()
    if len(candidato) != n_before:
        print(f'  dropped {n_before - len(candidato):,} exact-duplicate '
              f'candidacy rows before writing candidato.csv')
    candidato.to_csv(candidato_file, index=False)
    politico.to_csv(politico_file, index=False)
    return politico, candidato


def regular_election(results):
    """The year's regular election name (DS_ELEICAO), its most common one."""
    return results.groupby('year')['eleicao'].agg(
        lambda x: x.mode().iat[0] if x.notna().any() else None)


def supplementary_flag(results):
    """1 if the candidacy's election is not the year's regular election.

    Supplementary election names are free text ("ELEICAO SUPLEMENTAR DE X",
    "NOVA ELEICAO X", "MAJORITARIA X", "X MG 67A ZE"), so a name pattern
    misses many; every year has one regular name, and any other name is a
    supplementary election. A name that starts with the regular one is the
    regular election ("ELEICOES MUNICIPAIS 2020 AP": Macapa, postponed).
    NaN where the candidacy has no vote rows (no election name).
    """
    regular = results['year'].map(regular_election(results)).fillna('').astype(str)
    name = results['eleicao'].fillna('').astype(str)
    is_regular = pd.Series([n.startswith(r) for n, r in zip(name, regular)],
                           index=results.index)
    return (~is_regular).astype(float).where(results['eleicao'].notna())


def multiply_cartesian(list1, list2):
    outlist1 = []
    outlist2 = []
    for v1, v2 in itertools.product(list1, list2):
        outlist1 += [v1]
        outlist2 += [v2]
    return outlist1, outlist2


def clean_election(state, year):
    print('{0} {1}'.format(state, year))
    try:
        results = get_election_results(state, year)
        candidates = get_candidates(state, year)
    except FileNotFoundError:
        print('File not found')
        return pd.DataFrame()
    results = rename_columns(results, year)
    municipio_names = get_municipio_names(results)
    results = collapse_by_candidate(results, year)
    results = clean_variables(results, year)
    candidates = clean_candidates(candidates, year)
    results = merge_in_candidates(results, candidates, year=year)
    if int(year) % 4 == 0:
        results = pd.merge(results,
                           municipio_names,
                           on='municipio_id',
                           how='left',
                           validate='many_to_many')
    results = add_office_type(results)
    results = add_win_margin(results)
    return results


def get_election_results(state, year):
    infile = os.path.join(
        path.data_dir, 'TSE', year, 'votacao_candidato_munzona',
        'votacao_candidato_munzona_{0}_{1}.txt'.format(year, state))
    columns_file = os.path.join(path.data_dir, 'TSE', year,
                                'votacao_candidato_munzona',
                                'variable-description.csv')
    if year in ['1996', '2016', '2018', '2020', '2022', '2024']:
        infile = infile.replace('.txt', '.csv')
        results = pd.read_csv(infile, encoding='latin1', sep=';')
    else:
        results = pd.read_csv(infile, encoding='latin1', sep=';', header=None)
        columns = pd.read_csv(columns_file, sep=';')
        results.columns = columns['variable']
    return results


def rename_columns(results, year):
    column_mapping = get_column_mapping(year)
    return (results.loc[:,
                        column_mapping.keys()].rename(columns=column_mapping))


def get_column_mapping(year):
    if year in ['1996', '2016', '2018', '2020', '2022', '2024']:
        mapping = {
            'NM_CANDIDATO': 'politico',
            'DS_ELEICAO': 'eleicao',
            'SG_UF': 'estado',
            'DS_CARGO': 'office',
            'DS_SIT_TOT_TURNO': 'elected',
            'NR_TURNO': 'round',
            'CD_MUNICIPIO': 'municipio_id',
            'NM_MUNICIPIO': 'municipio',
            'QT_VOTOS_NOMINAIS': 'votes',
            'SG_UE': 'SIGLA_UE',
            'SQ_CANDIDATO': 'SQ_CANDIDATO',
            'NR_CANDIDATO': 'NUMERO_CAND',
        }
    else:
        mapping = {
            'NOME_CANDIDATO': 'politico',
            'DESCRICAO_ELEICAO': 'eleicao',
            'SIGLA_UF': 'estado',
            'DESCRICAO_CARGO': 'office',
            'DESC_SIT_CAND_TOT': 'elected',
            'NUM_TURNO': 'round',
            'CODIGO_MUNICIPIO': 'municipio_id',
            'NOME_MUNICIPIO': 'municipio',
            'TOTAL_VOTOS': 'votes',
            'SIGLA_UE': 'SIGLA_UE',
            'SQ_CANDIDATO': 'SQ_CANDIDATO',
            'NUMERO_CAND': 'NUMERO_CAND',
        }
    return mapping


def get_municipio_names(results):
    names = clean.clean_text_columns(
        results.loc[:, ('municipio', 'municipio_id')].drop_duplicates())
    return names


def collapse_by_candidate(results, year):
    if int(year) % 4 == 0:
        results['district'] = results['SIGLA_UE']
    else:
        results['district'] = results['estado']
    columns = [
        'eleicao',
        'district',
        'office',
        'round',
        'elected',
        'NUMERO_CAND',
        'SQ_CANDIDATO',
        'politico',
    ]
    return results.groupby(columns, as_index=False).agg({'votes': np.sum})


def clean_variables(results, year):
    results['elected'] = results['elected'].map(get_elected_mapping())
    results['electeddummy'] = results['elected'].str.match('elected').astype(
        float)
    results = clean.clean_text_columns(results)
    results['politico'] = clean.clean_text(results['politico'])
    if int(year) % 4 == 0:
        results['district'] = pd.to_numeric(
            results['district'].apply(clean_district), errors='coerce')
    return results


def clean_district(district):
    if district == 'sp':
        district = '71072'
    return district


def get_elected_mapping():
    return {
        'ELEITO': 'elected',
        'MÉDIA': 'elected',
        'ELEITO POR MÉDIA': 'elected',
        'ELEITO POR QP': 'elected',
        'SUPLENTE': 'deputy',
        'NÃO ELEITO': 'not elected',
        '2º TURNO': 'second round',
    }


def add_office_type(results):
    results.loc[results.office.str.
                match('VEREADOR|DEPUTADO ESTADUAL|DEPUTADO FEDERAL'),
                'office_type'] = 'pr'
    results.loc[
        results.office.str.match('PREFEITO|GOVERNADOR|PRESIDENTE|SENADOR'),
        'office_type'] = 'majority'
    return results


def add_win_margin(results):
    # Races are per election name (eleicao), so a supplementary race is not
    # pooled with the regular race in the same district and year. (Keyed on
    # the suplementar flag until 2026-12-04; it was never set.)
    # upperthreshold: the votes of the person who got
    # elected who got the fewest votes
    # lowerthreshold: the votes of the person who did
    # not get elected who got the most votes
    results.loc[results['electeddummy'] == True,
                'electedvotes'] = results['votes']
    results.loc[results['electeddummy'] == False,
                'notelectedvotes'] = results['votes']
    results['upperthreshold_pr'] = (results.groupby(
        ['year', 'district', 'office', 'round', 'coalition',
         'eleicao'])['electedvotes'].transform('min'))
    results['upperthreshold_majority'] = (results.groupby(
        ['year', 'district', 'office', 'round',
         'eleicao'])['electedvotes'].transform('min'))
    results['lowerthreshold_pr'] = (results.groupby(
        ['year', 'district', 'office', 'round', 'coalition',
         'eleicao'])['notelectedvotes'].transform('max'))
    results['lowerthreshold_majority'] = (results.groupby(
        ['year', 'district', 'office', 'round',
         'eleicao'])['notelectedvotes'].transform('max'))
    grouped = results.groupby(['district', 'office', 'round', 'eleicao'])
    results['nseats'] = grouped['electeddummy'].transform('sum')
    results['totalvotes'] = grouped['votes'].transform('sum')
    results['margin'] = results.apply(calculate_win_margin, axis=1)
    results.drop(
        columns=[
            'electedvotes',
            'notelectedvotes',
            'upperthreshold_pr',
            'upperthreshold_majority',
            'lowerthreshold_pr',
            'lowerthreshold_majority',
            'nseats',
            'totalvotes',
        ],
        inplace=True,
    )
    return results


def calculate_win_margin(row):
    if row.totalvotes == 0:
        return np.nan
    if not row['office_type'] in ['pr', 'majority']:
        return np.nan
    if row['office_type'] == 'majority' and row['electeddummy']:
        threshold = row['lowerthreshold_majority']
    if row['office_type'] == 'majority' and not row['electeddummy']:
        threshold = row['upperthreshold_majority']
    if row['office_type'] == 'pr' and row['electeddummy']:
        threshold = row['lowerthreshold_pr']
    if row['office_type'] == 'pr' and not row['electeddummy']:
        threshold = row['upperthreshold_pr']
    return (row['votes'] - threshold) * row['nseats'] / row['totalvotes']


def get_candidates(state, year):
    global TITULO_CPF_XWALK
    infile = os.path.join(path.data_dir, 'TSE', year, 'consulta_cand',
                          'consulta_cand_{0}_{1}.csv'.format(year, state))

    df = pd.read_csv(infile, encoding='latin1', sep=';')
    # TSE redacted CPFs from 2024 onwards; recover via titulo_eleitoral crosswalk.
    # Row-level coalesce: attempt recovery whenever any sentinel/blank CPF is
    # present in this state file, and only overwrite the sentinel rows. The
    # prior state-level `.all()` guard skipped recovery entirely whenever even
    # one row had a non-sentinel value (blank, "0", whitespace), which silently
    # zeroed out recovery for ~23 of 27 states in 2024.
    if ('NR_TITULO_ELEITORAL_CANDIDATO' in df.columns
            and 'NR_CPF_CANDIDATO' in df.columns):
        cpf_str = df['NR_CPF_CANDIDATO'].astype(str).str.strip('" ')
        sentinel = cpf_str.isin(['-1', '-4', '-5', '', 'nan', '0'])
        if sentinel.any():
            if TITULO_CPF_XWALK is None:
                TITULO_CPF_XWALK = build_titulo_cpf_crosswalk()
            df['titulo_key'] = df['NR_TITULO_ELEITORAL_CANDIDATO'].astype(str).str.zfill(12)
            df = df.merge(TITULO_CPF_XWALK, left_on='titulo_key',
                          right_on='titulo', how='left',
                          validate='many_to_one')
            recovered = sentinel & df['cpf_from_titulo'].notna()
            df.loc[recovered, 'NR_CPF_CANDIDATO'] = df.loc[recovered, 'cpf_from_titulo']
            print(f'  CPF recovery via titulo: {recovered.sum()}/{sentinel.sum()} '
                  f'sentinels recovered ({len(df)} total rows)')
            df = df.drop(columns=['titulo_key', 'titulo', 'cpf_from_titulo'])
    # TSE moved DS_DETALHE_SITUACAO_CAND to the complementar file in 2024,
    # under the name DS_SITUACAO_JULGAMENTO. If the main file lacks the
    # column or has only #NE/#NULO values, recover from complementar.
    status_col = 'DS_DETALHE_SITUACAO_CAND'
    status_missing = (status_col not in df.columns
                      or df[status_col].astype(str).str.strip('" ')
                      .isin(['#NE', '#NE#', '#NULO#', '', 'nan']).all())
    if status_missing:
        compl_file = os.path.join(
            path.data_dir, 'TSE', year, 'consulta_cand_complementar',
            'consulta_cand_complementar_{0}_{1}.csv'.format(year, state))
        if os.path.exists(compl_file):
            compl = pd.read_csv(compl_file, encoding='latin1', sep=';',
                                usecols=['SQ_CANDIDATO', 'DS_SITUACAO_JULGAMENTO'],
                                dtype=str)
            compl = compl.rename(columns={'DS_SITUACAO_JULGAMENTO': status_col})
            compl = compl.dropna(subset=[status_col])
            compl = compl[compl[status_col].str.strip('" ') != '#NE']
            if len(compl) > 0:
                compl['SQ_CANDIDATO'] = pd.to_numeric(
                    compl['SQ_CANDIDATO'], errors='coerce').astype(
                    df['SQ_CANDIDATO'].dtype)
                compl = compl.drop_duplicates('SQ_CANDIDATO')
                if status_col in df.columns:
                    df = df.drop(columns=[status_col])
                df = df.merge(compl, on='SQ_CANDIDATO', how='left',
                              validate='many_to_one')
                filled = df[status_col].notna().sum()
                print(f'  Status recovery from complementar: {filled}/{len(df)} rows')
    cols = get_candidate_column_mapping()
    df = df.rename(columns=cols)
    new_cols = set(df.columns).intersection(cols.values())
    df = df.loc[:, list(new_cols)]
    return df


def get_candidate_column_mapping():
    return {
        'ANO_ELEICAO': 'year',
        'SG_UF': 'estado',
        'SG_UE': 'district',
        'DS_CARGO': 'office',
        'SQ_CANDIDATO': 'SQ_CANDIDATO',
        'NR_CANDIDATO': 'NUMERO_CAND',
        'NM_CANDIDATO': 'politico',
        'NM_URNA_CANDIDATO': 'nome_urna',
        'NR_CPF_CANDIDATO': 'cpf',
        'DS_DETALHE_SITUACAO_CAND': 'status',
        'SG_PARTIDO': 'party',
        'NM_COLIGACAO': 'coalitionname',
        'DS_COMPOSICAO_COLIGACAO': 'coalition',
        'DS_NACIONALIDADE': 'nationality',
        'SG_UF_NASCIMENTO': 'birth_estado',
        'CD_MUNICIPIO_NASCIMENTO': 'birth_municipio_id',
        'NM_MUNICIPIO_NASCIMENTO': 'birth_municipio',
        'DT_NASCIMENTO': 'birthdate',
        'DS_GENERO': 'gender',
        'DS_GRAU_INSTRUCAO': 'education',
        'DS_ESTADO_CIVIL': 'marital_status',
        'DS_COR_RACA': 'race',
        'DS_OCUPACAO': 'occupation',
        'NR_DESPESA_MAX_CAMPANHA': 'campaignexpenditure',
        'VR_DESPESA_MAX_CAMPANHA': 'campaignexpenditure',
        'NR_TITULO_ELEITORAL_CANDIDATO': 'titulo',
    }



def clean_candidates(candidates, year):
    candidates = clean.clean_text_columns(
        candidates,
        exclude=[
            'estado',
            'birth_estado',
            'birthdate',
            'party',
            'coalition',
            'titulo',
        ],
    )
    candidates['birth_estado_id'] = clean.transform(candidates['birth_estado'],
                                                    'estado', 'estado_id')
    candidates['estado_id'] = clean.transform(candidates['estado'], 'estado',
                                              'estado_id')
    candidates['coalition'] = candidates['coalition'].fillna('#NULO#')
    candidates['coalition'] = candidates.apply(clean_coalition, axis=1)
    candidates['cpf'] = clean.clean_cpf(candidates.cpf)
    candidates['politico'] = clean.clean_text(candidates['politico'])
    if int(year) % 4 == 0:
        candidates['municipio_id'] = candidates['district']
    dedup_cols = ['district', 'office', 'NUMERO_CAND', 'SQ_CANDIDATO']
    if candidates['cpf'].notna().any():
        dedup_cols.append('cpf')
    candidates = candidates.drop_duplicates(subset=dedup_cols)
    candidates['birthdate'] = clean_birth_date(candidates.birthdate, year)
    return candidates


def clean_coalition(row):
    if row['coalition'] in ['#NULO#', '#NE#']:
        return row['party'].strip()
    else:
        return row['coalition'].strip()


def clean_birth_date(dates, year):
    date_format = '%d/%m/%Y'
    dates = pd.to_datetime(dates, format=date_format, errors='coerce')
    dates = dates.apply(string_from_date)
    print(dates.sample(10))
    return dates


def string_from_date(date):
    try:
        return datetime.strftime(date, '%Y-%m-%d')
    except:
        return ''


def merge_in_candidates(results, candidates, year):
    # NB: this outer join does NOT create spurious duplicate rows. It looks
    # like it does if you key the output on (year, SQ_CANDIDATO, round): that
    # flags ~1.1M "dups" in pre-2012 proportional-office (VEREADOR/DEPUTADO)
    # data. But SQ_CANDIDATO is a per-município code before ~2012 (reused
    # across thousands of munis — ~3,111 distinct values for ~385k rows in
    # 2000), so (year, SQ, round) collides across DISTINCT real candidacies
    # (a single key can cover >1,800 different people). Those are correct
    # rows, not merge artifacts — verified 2026-07-15, every row in the big
    # SQ groups has a distinct politico_id/muni/votes. The global candidacy
    # key is politico_id (or SQ_CANDIDATO + municipio_id for old years). This
    # corrects the "outer-join dup" NB in commit 0965d58. See data_catalog
    # _annotations/relationships/identifiers.yaml -> sq_candidato.
    if year == '2000':
        merge_vars = ['district', 'office', 'NUMERO_CAND', 'politico']
        results.drop(columns=['SQ_CANDIDATO'], inplace=True)
    else:
        # NUMERO_CAND differ some times across cand and results files
        # Should be sufficient to merge by SQ_CANDIDATO
        merge_vars = ['district', 'office', 'SQ_CANDIDATO', 'politico']
        results.drop(columns=['NUMERO_CAND'], inplace=True)
    return pd.merge(
        results,
        candidates,
        on=merge_vars,
        how='outer',
        validate='many_to_many',
    )  # .drop(columns=['NUMERO_CAND', 'SQ_CANDIDATO'])


politico, candidato = main()
