"""
Páginas do site · P02 — Página "Painel 1746"
Tipo: principal

O que faz:
    Refaz os dados do Painel 1746 (painel do José Salgado) com os chamados do dia e grava
    painel-1746.html a partir do modelo em pagina/painel_modelo.html. As contas seguem as do
    painel original (versão 4), conferidas contra ele nos meses em comum:
      - chamados com "poda" no nome do subtipo, de jan/2021 até o mês atual, cada chamado uma vez;
      - bairro pelo id_bairro do chamado (cadastro de bairros do data.rio);
      - por bairro, mês e subtipo: chamados, fechados, soma dos dias até fechar (cada chamado
        limitado a 365 dias), fechados em até 30 dias, fechados com solução (com soma de dias e
        em até 30 dias), fechados com providências e fechados sem poda (sem possibilidade,
        não constatado, cancelado, de ofício, com informação);
      - as 400 ruas com mais chamados, cada uma no bairro onde tem mais chamados;
      - chuva por bairro e mês: a do painel original (pluviômetros do Alerta Rio até dez/2024).
    Sem o arquivo de chamados do painel (a coleta não rodou), a etapa não faz nada.

Lê:
    painel_chamados.csv.gz, bairros_id.csv e logradouros_id.csv (dados_entrada, gravados pela
    coleta), pagina/painel_modelo.html, pagina/painel_bairros.json, pagina/painel_chuva.json,
    pagina/painel_subtipos.json
Grava:
    saidas/site/painel-1746.html
Usado em:
    Site (aba Painel 1746).
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _comum import *   # caminhos das pastas e arquivos; passa a trabalhar na pasta trabalho/

import json
import numpy as np
import pandas as pd

arq = os.path.join(ENTRADA, 'painel_chamados.csv.gz')
if not os.path.exists(arq):
    print('sem', arq, '— o Painel 1746 fica como está')
    sys.exit(0)

PG = os.path.join(RAIZ, 'pagina')
bairros = json.load(open(os.path.join(PG, 'painel_bairros.json'), encoding='utf-8'))
poda_flag = json.load(open(os.path.join(PG, 'painel_subtipos.json'), encoding='utf-8'))
chuva = pd.DataFrame(json.load(open(os.path.join(PG, 'painel_chuva.json'), encoding='utf-8')), columns=['bairro', 'mes', 'chuva', 'dias'])

df = pd.read_csv(arq, low_memory=False)
df = df.drop_duplicates('id_chamado', keep='last')
df['ini'] = pd.to_datetime(df.data_inicio, errors='coerce'); df['fim'] = pd.to_datetime(df.data_fim, errors='coerce')
df = df[df.ini.notna() & (df.ini >= '2021-01-01') & (df.ini <= pd.Timestamp(DATA_FIM) + pd.Timedelta(days=1))]
nb = pd.read_csv(os.path.join(ENTRADA, 'bairros_id.csv')).dropna().drop_duplicates('id_bairro').set_index('id_bairro').nome
nl = pd.read_csv(os.path.join(ENTRADA, 'logradouros_id.csv')).dropna().drop_duplicates('id_logradouro').set_index('id_logradouro').nome
B = {b['n']: i for i, b in enumerate(bairros)}
df['b'] = df.id_bairro.map(nb).map(B)
print('chamados:', len(df), '| sem bairro do painel:', int(df.b.isna().sum()))
df = df[df.b.notna()].copy(); df['b'] = df.b.astype(int)

meses = list(pd.period_range('2021-01', pd.Timestamp(DATA_FIM).to_period('M'), freq='M').astype(str))
M = {m: i for i, m in enumerate(meses)}
df['m'] = df.ini.dt.strftime('%Y-%m').map(M).astype(int)
sub = df.subtipo.fillna('(sem subtipo)').value_counts()
subtipos = [dict(n=n, k=int(k), poda=bool(poda_flag.get(n, False))) for n, k in sub.items()]
S = {x['n']: i for i, x in enumerate(subtipos)}
df['sb'] = df.subtipo.fillna('(sem subtipo)').map(S)

dias = ((df.fim - df.ini).dt.total_seconds() / 86400).clip(upper=365)
fech = df.fim.notna()
sol = df.status.eq('Fechado com solução')
df['nf'] = fech.astype(int); df['sd'] = dias.where(fech, 0); df['a30'] = (fech & (dias <= 30)).astype(int)
df['ns'] = sol.astype(int); df['ss'] = dias.where(sol, 0); df['s30'] = (sol & (dias <= 30)).astype(int)
df['np'] = df.status.eq('Fechado com providências').astype(int)
df['nse'] = df.status.isin(['Sem possibilidade de atendimento', 'Não constatado', 'Cancelado', 'Fechado de Ofício', 'Fechado com informação']).astype(int)
df['c'] = 1
V = ['c', 'nf', 'sd', 'a30', 'ns', 'ss', 's30', 'np', 'nse']


def linhas(g):
    g = g.copy(); g[['sd', 'ss']] = g[['sd', 'ss']].round(1)
    return g


bms = linhas(df.groupby(['b', 'm', 'sb'])[V].sum().reset_index())
bm = linhas(df.groupby(['b', 'm'])[V].sum().reset_index())
chuva['b'] = chuva.bairro.map(B); chuva['m'] = chuva.mes.map(M)
bm = bm.merge(chuva.dropna(subset=['b', 'm']).astype({'b': int, 'm': int})[['b', 'm', 'chuva', 'dias']], on=['b', 'm'], how='left')
J = lambda v: None if pd.isna(v) else (int(v) if float(v).is_integer() else float(v))
bm_l = [[int(r.b), int(r.m), int(r.c), J(r.chuva), J(r.dias), int(r.nf), float(r.sd), int(r.a30), int(r.ns), float(r.ss), int(r.s30), int(r.np), int(r.nse)]
        for r in bm.itertuples()]
bms_l = [[int(r.b), int(r.m), int(r.sb), int(r.c), int(r.nf), float(r.sd), int(r.a30), int(r.ns), float(r.ss), int(r.s30), int(r.np), int(r.nse)]
         for r in bms.itertuples()]

# Ruas: as 400 com mais chamados (pelo id do logradouro), no bairro onde têm mais chamados
r = df[df.id_logradouro.notna()]
top = r.id_logradouro.value_counts().head(400).index
ruas, rm = [], []
for i, lg in enumerate(top):
    x = r[r.id_logradouro == lg]
    ruas.append(dict(n=str(nl.get(lg, f'Logradouro {int(lg)}')), b=int(x.b.mode().iat[0])))
    rm += [[i, int(m), int(c), int(sb)] for (m, sb), c in x.groupby(['m', 'sb']).size().items()]

dados = dict(versao=4, subtipos=subtipos, bms=bms_l, status={k: int(v) for k, v in df.status.value_counts().items()},
             exemplo=False, fonte=('Base pública do 1746 (data.rio), atualizada todo dia: chamados de poda de jan/2021 até '
                                   f'{pd.Timestamp(DATA_FIM):%d/%m/%Y}, sem duplicados; chuva dos pluviômetros do Alerta Rio até dez/2024'),
             gerado_em=None, meses=meses, bairros=bairros, bm=bm_l, ruas=ruas, rm=rm)
txt = json.dumps(dados, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
pagina = open(os.path.join(PG, 'painel_modelo.html'), encoding='utf-8').read().replace('window.__DADOS__=__DADOS__;', 'window.__DADOS__=' + txt + ';')
os.makedirs(os.path.join(SAIDAS, 'site'), exist_ok=True)
open(os.path.join(SAIDAS, 'site', 'painel-1746.html'), 'w', encoding='utf-8').write(pagina)
print('página:', os.path.join(SAIDAS, 'site', 'painel-1746.html'), f'({len(pagina) / 1e6:.2f} MB)', '| meses:', meses[0], 'a', meses[-1])
