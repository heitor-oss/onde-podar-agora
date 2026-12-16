"""
Atualização diária do site: baixa os chamados novos, completa CEP e setor, refaz todas as
etapas com a data do dia e grava as três páginas na raiz do repositório.

Uso:
    python codigo/atualizacao/rodar_diario.py                 # coleta no BigQuery (precisa de credenciais)
    python codigo/atualizacao/rodar_diario.py --local PASTA   # teste sem BigQuery: usa os 4 arquivos de PASTA
                                                              # como se tivessem vindo da coleta
Opções:
    --sem-clima      não busca dias novos no Open-Meteo (usa o arquivo do repositório)
    --nao-copiar     não copia as páginas para a raiz do repositório (deixa em codigo/saidas/site)
    --ate AAAA-MM-DD só usa chamados abertos até essa data (para testar com uma data passada)

Variáveis de ambiente:
    GCP_PROJECT, GOOGLE_APPLICATION_CREDENTIALS   projeto e chave do Google Cloud (coleta)
    PODA_CONTAGEM                                 contagem dos sinais da nota (padrão: enderecos_servico)
"""
import os, sys, glob, json, gzip, shutil, argparse, subprocess, tempfile, time
import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
CODIGO = os.path.dirname(AQUI)
REPO = os.path.dirname(CODIGO)
REF = os.path.join(AQUI, 'referencia')
sys.path.insert(0, AQUI)
from enriquecer import Enriquecedor, COLS_ENR
import coletar

INICIO_ANALISE = '2022-09-01'
SUBTIPOS_ANALISE = ['Poda de árvore em logradouro', 'Poda de árvore em vias públicas', 'Remoção de árvore em logradouro',
                    'Avaliação de risco de queda da árvore', 'Retirada de árvore caída', 'Poda e remoção de árvore',
                    'Remoção de árvore em vias públicas', 'Árvore - Poda', 'Árvore - Remoção']
PAGINAS = ['index.html', 'barra.js', 'picos-de-chamados.html', 'painel-1746.html']


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def ler_local(pasta):
    """Os 4 arquivos originais, sem as colunas de enriquecimento: o que a coleta traria."""
    arqs = {}
    for f in sorted(glob.glob(os.path.join(pasta, '*chamados_completo_com_cep_parte*de4.csv'))):
        arqs.setdefault(f.split('parte')[1][0], f)
    df = pd.concat([pd.read_csv(arqs[k], low_memory=False) for k in sorted(arqs)], ignore_index=True)
    return df[[c for c in coletar.COLUNAS if c in df.columns]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--local'); ap.add_argument('--sem-clima', action='store_true')
    ap.add_argument('--nao-copiar', action='store_true'); ap.add_argument('--ate')
    ap.add_argument('--deslocar-dias', type=int, default=0, help='só para teste: adianta todas as datas em N dias')
    ap.add_argument('--trabalho', default=os.path.join(tempfile.gettempdir(), 'poda_trabalho'))
    a = ap.parse_args()
    t0 = time.time()
    entrada = os.path.join(a.trabalho, 'entrada'); trabalho = os.path.join(a.trabalho, 'etapas')
    for p in (entrada, trabalho):
        shutil.rmtree(p, ignore_errors=True); os.makedirs(p)

    # 1. Coleta
    if a.local:
        log('coleta: arquivos locais de', a.local)
        bruto = ler_local(a.local)
        bairros = pd.read_csv(os.path.join(REF, 'bairros_id.csv'))
        logradouros = pd.read_csv(os.path.join(REF, 'logradouros_id.csv.gz'))
    else:
        log('coleta: BigQuery', coletar.TABELA)
        bruto = coletar.chamados_bigquery()
        try:
            bairros, logradouros = coletar.cadastros_bigquery()
        except Exception as e:
            log('aviso: cadastros do data.rio indisponíveis, usando os da referência:', str(e)[:200])
            bairros = pd.read_csv(os.path.join(REF, 'bairros_id.csv'))
            logradouros = pd.read_csv(os.path.join(REF, 'logradouros_id.csv.gz'))
    if a.deslocar_dias:   # teste: simula dias novos depois do fim do arquivo de clima
        for c in ['data_inicio', 'data_fim', 'data_alvo_finalizacao', 'data_alvo_diagnostico', 'data_real_diagnostico']:
            d = pd.to_datetime(bruto[c], errors='coerce') + pd.Timedelta(days=a.deslocar_dias)
            bruto[c] = d.dt.strftime('%Y-%m-%d %H:%M:%S').where(d.notna(), None)
    bruto['ini'] = pd.to_datetime(bruto.data_inicio, errors='coerce')
    hoje = pd.Timestamp.now(tz='America/Sao_Paulo').tz_localize(None)
    limite = pd.Timestamp(a.ate) + pd.Timedelta(days=1) if a.ate else hoje
    bruto = bruto[bruto.ini.notna() & (bruto.ini < limite)]
    if a.ate:   # simula a base como ela estaria naquele dia: o que fechou depois volta a estar aberto
        fim = pd.to_datetime(bruto.data_fim, errors='coerce')
        depois = fim >= limite
        bruto.loc[depois, ['data_fim']] = np.nan
        bruto.loc[depois, 'status'] = 'Em Andamento'
    data_fim = bruto.ini.max().normalize()
    log(f'{len(bruto):,} chamados; último dia com chamados: {data_fim.date()}')

    # 2. Base das análises: manejo arbóreo desde set/2022, com CEP e setor
    base = bruto[(bruto.tipo == 'Manejo Arbóreo') & bruto.subtipo.isin(SUBTIPOS_ANALISE) & (bruto.ini >= INICIO_ANALISE)].copy()
    base = Enriquecedor().enriquecer(base.drop(columns='ini'))
    resumo_local = base.origem_local.value_counts().to_dict()
    log('base das análises:', f'{len(base):,} chamados;', 'local:', resumo_local)
    colunas = coletar.COLUNAS + COLS_ENR
    base = base[colunas]
    for k, parte in enumerate(np.array_split(np.arange(len(base)), 4), start=1):
        base.iloc[parte].to_csv(os.path.join(entrada, f'chamados_completo_com_cep_parte{k}de4.csv'), index=False)

    # 3. Painel 1746: chamados com "poda" no subtipo desde 2021, e os cadastros de nomes
    painel = bruto[bruto.subtipo.fillna('').str.lower().str.contains('poda')]
    painel[['id_chamado', 'data_inicio', 'data_fim', 'id_bairro', 'id_logradouro', 'subtipo', 'status']].to_csv(
        os.path.join(entrada, 'painel_chamados.csv.gz'), index=False, compression='gzip')
    bairros.to_csv(os.path.join(entrada, 'bairros_id.csv'), index=False)
    logradouros.to_csv(os.path.join(entrada, 'logradouros_id.csv'), index=False)

    # 4. Arquivos fixos e clima
    with gzip.open(os.path.join(REF, 'setores.csv.gz'), 'rb') as fi, open(os.path.join(entrada, 'dados_finais_setor_v3_subtipos1a9.csv'), 'wb') as fo:
        shutil.copyfileobj(fi, fo)
    shutil.copy(os.path.join(CODIGO, 'dados_entrada', 'clima_estacoes_rio.zip'), entrada)
    clima = os.path.join(entrada, 'clima_diario_rio_openmeteo.csv')
    shutil.copy(os.path.join(CODIGO, 'dados_entrada', 'clima_diario_rio_openmeteo.csv'), clima)
    if not a.sem_clima:
        try:
            coletar.clima_openmeteo(clima, ate=data_fim + pd.Timedelta(days=10))
        except Exception as e:
            log('aviso: Open-Meteo indisponível, clima fica como está:', str(e)[:200])
    # As etapas precisam de clima em todos os dias até o último chamado (e de linhas até 10 dias
    # depois). Dia sem clima (Open-Meteo fora do ar) entra como sem chuva e com a rajada mediana,
    # e fica registrado em dados/atualizacao.json.
    w = pd.read_csv(clima, parse_dates=['data']).set_index('data')
    w = w.reindex(pd.date_range(w.index.min(), max(w.index.max(), data_fim + pd.Timedelta(days=10))))
    sem_clima = w.loc[:data_fim].chuva_media.isna()
    dias_sem_clima = [str(d.date()) for d in sem_clima[sem_clima].index]
    if dias_sem_clima:
        m = w.loc[:data_fim].index[sem_clima]
        w.loc[m, ['chuva_media', 'chuva_max', 'chuva_hora_max']] = 0.0
        w.loc[m, 'rajada_max'] = round(float(w.rajada_max.median()))
        log(f'aviso: {len(dias_sem_clima)} dias sem clima, preenchidos sem chuva (de {dias_sem_clima[0]} a {dias_sem_clima[-1]})')
    w['chuva_3d_ant'] = w.chuva_media.shift(1).rolling(3).sum().round(1)
    w['chuva_7d_ant'] = w.chuva_media.shift(1).rolling(7).sum().round(1)
    w['rajada_max'] = w.rajada_max.round().astype('Int64')
    w.rename_axis('data').reset_index().to_csv(clima, index=False, date_format='%Y-%m-%d')

    # 5. Todas as etapas, com a data do dia
    env = dict(os.environ, PODA_ENTRADA=entrada, PODA_TRABALHO=trabalho, PODA_DATA_FIM=str(data_fim.date()))
    env.setdefault('PODA_CONTAGEM', 'enderecos_servico')
    log('etapas: data de referência', data_fim.date(), '| contagem', env['PODA_CONTAGEM'])
    r = subprocess.run([sys.executable, os.path.join(CODIGO, 'rodar_tudo.py'), '--site'], env=env)
    if r.returncode:
        sys.exit(r.returncode)

    # 6. Páginas na raiz do repositório
    site = os.path.join(CODIGO, 'saidas', 'site')
    info = dict(dados_ate=str(data_fim.date()), gerado_em=hoje.strftime('%Y-%m-%d %H:%M'), chamados_coletados=int(len(bruto)),
                chamados_analise=int(len(base)), chamados_painel=int(len(painel)), contagem=env['PODA_CONTAGEM'],
                local_dos_chamados=resumo_local, dias_sem_clima=dias_sem_clima, fonte=('arquivos locais' if a.local else coletar.TABELA))
    os.makedirs(os.path.join(site, 'dados'), exist_ok=True)
    json.dump(info, open(os.path.join(site, 'dados', 'atualizacao.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if not a.nao_copiar:
        for f in PAGINAS:
            if os.path.exists(os.path.join(site, f)):
                shutil.copy(os.path.join(site, f), os.path.join(REPO, f))
        os.makedirs(os.path.join(REPO, 'dados'), exist_ok=True)
        for f in glob.glob(os.path.join(site, 'dados', '*')):
            shutil.copy(f, os.path.join(REPO, 'dados', os.path.basename(f)))
    log(f'pronto em {time.time() - t0:.0f} s:', json.dumps(info, ensure_ascii=False))


if __name__ == '__main__':
    main()
