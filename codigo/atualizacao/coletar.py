"""
Atualização diária · Coleta dos dados novos

O que faz:
    1. Chamados do 1746 na base pública da Prefeitura no BigQuery
       (datario.adm_central_atendimento_1746.chamado), desde jan/2021: os de Manejo Arbóreo
       (base das análises) e os de qualquer tipo com "poda" no subtipo (Painel 1746).
       Lê só as colunas usadas e confere antes, com uma consulta de teste, quantos GB a
       consulta vai ler. Cada chamado aparece uma vez, na versão mais recente.
    2. Clima diário da cidade no Open-Meteo (sem chave): chuva média e máxima entre pontos
       da cidade, maior chuva em 1 hora e maior rajada. Os dias novos são acrescentados ao
       arquivo que já existe; os antigos não mudam.

Credenciais do Google Cloud:
    A consulta precisa de um projeto do Google Cloud (o sandbox gratuito basta). No GitHub,
    o fluxo de trabalho grava a chave da conta de serviço num arquivo e aponta
    GOOGLE_APPLICATION_CREDENTIALS para ele; o ID do projeto vai em GCP_PROJECT.
"""
import os, json, time, urllib.request, urllib.parse
import numpy as np
import pandas as pd

TABELA = 'datario.adm_central_atendimento_1746.chamado'
INICIO = '2021-01-01'
LIMITE_GB = float(os.environ.get('PODA_LIMITE_GB', '60'))
COLUNAS = ['id_chamado', 'id_origem_ocorrencia', 'data_inicio', 'data_fim', 'id_bairro', 'id_territorialidade',
           'id_logradouro', 'numero_logradouro', 'id_unidade_organizacional', 'nome_unidade_organizacional',
           'id_unidade_organizacional_mae', 'unidade_organizacional_ouvidoria', 'categoria', 'id_tipo', 'tipo',
           'id_subtipo', 'subtipo', 'status', 'longitude', 'latitude', 'data_alvo_finalizacao',
           'data_alvo_diagnostico', 'data_real_diagnostico', 'tempo_prazo', 'prazo_unidade', 'prazo_tipo',
           'dentro_prazo', 'situacao', 'tipo_situacao', 'justificativa_status', 'reclamacoes',
           'extracted_at', 'updated_at', 'data_particao']
DATAS = ['data_inicio', 'data_fim', 'data_alvo_finalizacao', 'data_alvo_diagnostico', 'data_real_diagnostico']


def chamados_bigquery(projeto=None):
    """Baixa os chamados de manejo arbóreo e de poda desde 2021. Devolve um DataFrame com as
    colunas dos 4 arquivos originais (as que não existirem na tabela ficam vazias)."""
    from google.cloud import bigquery
    projeto = projeto or os.environ.get('GCP_PROJECT')
    cliente = bigquery.Client(project=projeto)
    ds, tb = TABELA.split('.')[1:]
    existentes = cliente.query(f"SELECT column_name, data_type FROM `datario.{ds}.INFORMATION_SCHEMA.COLUMNS` "
                               f"WHERE table_name = '{tb}'").to_dataframe(create_bqstorage_client=False)
    tipos = dict(zip(existentes.column_name, existentes.data_type))
    faltam = [c for c in COLUNAS if c not in tipos]
    if faltam:
        print('aviso: colunas que não existem na tabela (ficam vazias):', faltam)
    sel = []
    for c in COLUNAS:
        if c not in tipos:
            continue
        t = tipos[c]
        if c in DATAS + ['extracted_at', 'updated_at'] and t in ('TIMESTAMP', 'DATETIME'):
            sel.append(f"FORMAT_DATETIME('%Y-%m-%d %H:%M:%S', DATETIME({c}, 'America/Sao_Paulo')) AS {c}"
                       if t == 'TIMESTAMP' else f"FORMAT_DATETIME('%Y-%m-%d %H:%M:%S', {c}) AS {c}")
        else:
            sel.append(c)
    di = "DATETIME(data_inicio, 'America/Sao_Paulo')" if tipos.get('data_inicio') == 'TIMESTAMP' else 'data_inicio'
    filtro = f"{di} >= DATETIME('{INICIO}') AND (tipo = 'Manejo Arbóreo' OR LOWER(subtipo) LIKE '%poda%')"
    if tipos.get('data_particao') == 'DATE':      # a tabela é particionada pela data de abertura
        filtro = f"data_particao >= DATE_SUB(DATE('{INICIO}'), INTERVAL 1 DAY) AND " + filtro
    sql = f"SELECT {', '.join(sel)} FROM `{TABELA}` WHERE {filtro}"
    teste = cliente.query(sql, job_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False))
    gb = teste.total_bytes_processed / 1e9
    print(f'consulta de teste: vai ler {gb:.1f} GB (limite {LIMITE_GB:.0f} GB)')
    if gb > LIMITE_GB:
        raise RuntimeError(f'A consulta leria {gb:.1f} GB, acima do limite de {LIMITE_GB:.0f} GB. Nada foi baixado.')
    t0 = time.time()
    df = cliente.query(sql).to_dataframe(create_bqstorage_client=False)
    print(f'{len(df):,} linhas em {time.time() - t0:.0f} s')
    for c in COLUNAS:
        if c not in df.columns:
            df[c] = np.nan
    ordem = 'data_particao' if df.data_particao.notna().any() else 'updated_at'
    df = df.sort_values(ordem, na_position='first').drop_duplicates('id_chamado', keep='last')
    return df[COLUNAS].reset_index(drop=True)


def cadastros_bigquery(projeto=None):
    """Nomes dos bairros e dos logradouros pelo id (cadastros do data.rio, datario.dados_mestres).
    Devolve (bairros, logradouros), cada um com as colunas id_* e nome."""
    from google.cloud import bigquery
    cliente = bigquery.Client(project=projeto or os.environ.get('GCP_PROJECT'))
    out = []
    for tabela, chave in [('bairro', 'id_bairro'), ('logradouro', 'id_logradouro')]:
        cols = cliente.query(f"SELECT column_name, data_type FROM `datario.dados_mestres.INFORMATION_SCHEMA.COLUMNS` "
                             f"WHERE table_name = '{tabela}'").to_dataframe(create_bqstorage_client=False)
        c = dict(zip(cols.column_name, cols.data_type))
        nomes = [k for k in ['nome_completo', 'nome', 'logradouro', 'nome_logradouro', 'bairro', 'nome_bairro'] if c.get(k) == 'STRING']
        if chave not in c or not nomes:
            raise RuntimeError(f'dados_mestres.{tabela}: colunas não reconhecidas {list(c)}')
        t = cliente.query(f"SELECT CAST({chave} AS INT64) AS {chave}, {nomes[0]} AS nome FROM `datario.dados_mestres.{tabela}`").to_dataframe(create_bqstorage_client=False)
        out.append(t.dropna().drop_duplicates(chave))
        print(f'dados_mestres.{tabela}: {len(t)} linhas (nome = {nomes[0]})')
    return tuple(out)


# ----------------------------------------------------------------------- clima (Open-Meteo)
# Pontos da cidade consultados: uma grade de 9 pontos que cobre do Centro à Zona Oeste.
PONTOS = [(-22.91, -43.18), (-22.97, -43.19), (-22.89, -43.28), (-22.84, -43.32), (-22.92, -43.37),
          (-22.98, -43.40), (-22.88, -43.47), (-22.90, -43.56), (-22.92, -43.68)]


def _get(url, params, tentativas=3):
    q = url + '?' + urllib.parse.urlencode(params, safe=',')
    for k in range(tentativas):
        try:
            with urllib.request.urlopen(q, timeout=60) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            if k == tentativas - 1:
                raise
            time.sleep(5 * (k + 1))


def _horario(url, params):
    r = _get(url, params)
    r = r if isinstance(r, list) else [r]
    hs = []
    for k, p in enumerate(r):
        h = pd.DataFrame(p['hourly']); h['time'] = pd.to_datetime(h['time']); h['ponto'] = k
        hs.append(h)
    return pd.concat(hs)


def clima_openmeteo(arquivo, ate=None):
    """Acrescenta ao arquivo de clima os dias que faltam até `ate` (padrão: hoje). Dias com mais de
    80 dias vêm do arquivo histórico do Open-Meteo (ERA5); os recentes, da API de previsão, que
    guarda os últimos 92 dias."""
    w = pd.read_csv(arquivo, parse_dates=['data'])
    ultimo = w.data.max()
    hoje = pd.Timestamp.now(tz='America/Sao_Paulo').tz_localize(None).normalize()
    ate = min(pd.Timestamp(ate), hoje) if ate else hoje
    if ultimo >= ate:
        print('clima já está em dia até', ultimo.date())
        return w
    ini = ultimo + pd.Timedelta(days=1)
    base = dict(latitude=','.join(str(a) for a, _ in PONTOS), longitude=','.join(str(o) for _, o in PONTOS),
                hourly='precipitation,wind_gusts_10m', timezone='America/Sao_Paulo', wind_speed_unit='kmh')
    corte = hoje - pd.Timedelta(days=80)
    partes = []
    if ini < corte:
        partes.append(_horario('https://archive-api.open-meteo.com/v1/archive',
                               dict(base, start_date=str(ini.date()), end_date=str(min(ate, corte - pd.Timedelta(days=1)).date()))))
    if ate >= corte:
        partes.append(_horario('https://api.open-meteo.com/v1/forecast', dict(base, past_days=92, forecast_days=1)))
    h = pd.concat(partes)
    h['data'] = h.time.dt.normalize()
    h = h.dropna(subset=['precipitation'])
    dia_ponto = h.groupby(['data', 'ponto']).agg(chuva=('precipitation', 'sum'), hora=('precipitation', 'max'), rajada=('wind_gusts_10m', 'max'))
    d = dia_ponto.groupby('data').agg(chuva_media=('chuva', 'mean'), chuva_max=('chuva', 'max'),
                                       chuva_hora_max=('hora', 'max'), rajada_max=('rajada', 'max')).reset_index()
    d = d[(d.data >= ini) & (d.data <= ate)].drop_duplicates('data', keep='first')
    if d.empty:
        print('clima: nenhum dia novo retornado')
        return w
    novo = pd.concat([w[['data', 'chuva_media', 'chuva_max', 'chuva_hora_max', 'rajada_max']], d.round(1)], ignore_index=True)
    novo = novo.drop_duplicates('data', keep='first').sort_values('data').set_index('data').asfreq('D')
    novo['rajada_max'] = novo.rajada_max.round().astype('Int64')
    novo['chuva_3d_ant'] = novo.chuva_media.shift(1).rolling(3).sum().round(1)
    novo['chuva_7d_ant'] = novo.chuva_media.shift(1).rolling(7).sum().round(1)
    novo = novo.reset_index()
    novo.to_csv(arquivo, index=False, date_format='%Y-%m-%d')
    print(f'clima: {len(d)} dias novos, agora até {novo.data.max().date()}')
    return novo
