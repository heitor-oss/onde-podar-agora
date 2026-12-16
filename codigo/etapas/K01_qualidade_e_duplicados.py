"""
Qualidade dos dados · K01 — Relatório de qualidade e duplicados
Tipo: principal

O que faz:
    Mede a qualidade da base do 1746: duplicados (cadastro em dobro, mesmo endereço e assunto
    no mesmo dia, pedido novo com outro ainda aberto no mesmo endereço, registros da Ouvidoria),
    campos vazios, datas, coordenadas e números de endereço inválidos e valores atípicos
    (tempos de atendimento, fechamento em massa, endereços com muitos chamados). Depois mede o
    efeito de tirar os duplicados na nota por CEP: hoje e no teste no passado (jul/2024, jan/2025
    e jul/2025, sem o sinal do Modelo 1, que é igual nas variantes).

Lê:
    4 partes dos chamados (dados_entrada); cepg.pkl (J02), se existir, para a chance do Modelo 1
Grava:
    saidas/qualidade_resumo.json, saidas/qualidade_chamados_marcados.csv, saidas/qualidade_mensal.csv
Usado em:
    Relatório de qualidade dos dados do 1746 (poda).
"""
import os, sys, glob, re, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _comum import *   # caminhos das pastas e arquivos; passa a trabalhar na pasta trabalho/

import pandas as pd, numpy as np

FIM_DADOS = pd.Timestamp(DATA_FIM) + pd.Timedelta(days=1)          # mesma data de referência da nota (J02)
BBOX = dict(lat=(-23.10, -22.73), lon=(-43.80, -43.09))   # retângulo do município
UNIDADE = {'COMLURB - Companhia Municipal de Limpeza Urbana': 'COMLURB',
           'Ouvidoria COMLURB': 'Ouvidoria', 'COR - Centro de Operações Rio': 'COR'}
R = {}   # resumo que vai para o JSON

# ---------------------------------------------------------------- 1. Base
arquivos = {}
for f in sorted(glob.glob(os.path.join(ENTRADA, '*chamados_completo_com_cep_parte*de4.csv'))):
    arquivos.setdefault(int(re.search(r'parte(\d)de4', f).group(1)), f)
partes = []
for n in [1, 2, 4, 3]:                      # mesma ordem de A01
    x = pd.read_csv(arquivos[n], low_memory=False); x['parte'] = n; partes.append(x)
df = pd.concat(partes, ignore_index=True)
df['u'] = df.nome_unidade_organizacional.map(UNIDADE)
df['ini'] = pd.to_datetime(df.data_inicio); df['fim'] = pd.to_datetime(df.data_fim, errors='coerce')
df['d'] = df.ini.dt.normalize()
s = df.subtipo
df['fam'] = np.select([s.str.contains('Poda'), s.eq('Avaliação de risco de queda da árvore'),
                       s.eq('Retirada de árvore caída'), s.str.contains('Remoção')],
                      ['poda', 'risco', 'queda', 'remocao'], 'outro')
num_ok = (df.numero_logradouro > 0) & (df.numero_logradouro <= 99999) & df.id_logradouro.notna()
R['base'] = dict(chamados=len(df), colunas=int(df.shape[1] - 5),
                 por_parte=df.parte.value_counts().sort_index().to_dict(),
                 inicio=str(df.ini.min()), fim=str(df.ini.max()),
                 por_unidade=df.u.value_counts().to_dict(), por_familia=df.fam.value_counts().to_dict(),
                 por_categoria=df.categoria.value_counts().to_dict(),
                 por_ano=df.ini.dt.year.value_counts().sort_index().to_dict())

# ---------------------------------------------------------------- 2. Duplicados
D = {}
D['id_repetido'] = int(df.id_chamado.duplicated().sum())
# 2a. cadastro em dobro: mesmo segundo de abertura, mesmo assunto e mesmo endereço
k_dobro = ['data_inicio', 'subtipo', 'id_logradouro', 'numero_logradouro']
df['dup_dobro'] = df.duplicated(subset=k_dobro, keep='first')
D['cadastro_em_dobro'] = int(df.dup_dobro.sum())
# 2b. mesmo endereço (logradouro + número válido), mesma família de assunto, mesmo dia
base_end = df[num_ok & (df.fam != 'outro') & ~df.dup_dobro]
m = base_end.duplicated(subset=['fam', 'id_logradouro', 'numero_logradouro', 'd'], keep='first')
df['dup_mesmo_dia'] = False; df.loc[m[m].index, 'dup_mesmo_dia'] = True
D['mesmo_dia'] = {f: int(m[base_end.fam == f].sum()) for f in ['poda', 'risco', 'remocao', 'queda']}
D['mesmo_dia_por_unidade'] = base_end[m].u.value_counts().to_dict()
D['mesmo_dia_pct'] = {f: round(100 * m[base_end.fam == f].mean(), 2) for f in ['poda', 'risco', 'remocao', 'queda']}
# 2c. pedido de serviço aberto enquanto outro do mesmo tipo estava aberto no mesmo endereço
S = df[num_ok & df.categoria.eq('Serviço') & df.fam.isin(['poda', 'risco', 'remocao']) & ~df.dup_dobro].copy()
S['fimx'] = S.fim.fillna(FIM_DADOS + pd.Timedelta(days=1))
S = S.sort_values(['fam', 'id_logradouro', 'numero_logradouro', 'ini', 'id_chamado'])
chave = ['fam', 'id_logradouro', 'numero_logradouro']
S['aberto_antes'] = S.groupby(chave).fimx.transform(lambda v: v.cummax().shift(1)) > S.ini
S['ja_houve'] = S.groupby(chave).cumcount() > 0
df['dup_sobreposto'] = False; df.loc[S.index[S.aberto_antes], 'dup_sobreposto'] = True
D['sobreposto'] = {f: int(S[S.fam == f].aberto_antes.sum()) for f in ['poda', 'risco', 'remocao']}
D['sobreposto_pct'] = {f: round(100 * S[S.fam == f].aberto_antes.mean(), 1) for f in ['poda', 'risco', 'remocao']}
D['sobreposto_poda_status'] = S[(S.fam == 'poda') & S.aberto_antes].status.value_counts().to_dict()
D['ja_houve_pedido_pct'] = {f: round(100 * S[S.fam == f].ja_houve.mean(), 1) for f in ['poda', 'risco', 'remocao']}
# 2d. registros da Ouvidoria (reclamação, crítica, elogio...) contados como pedido
df['ouvidoria'] = df.u.eq('Ouvidoria')
idade = (FIM_DADOS - df.ini).dt.days
fila = df.subtipo.str.contains('Poda') & df.status.isin(['Aberto', 'Em Andamento']) & (idade <= 730) & df.cep.notna()
risco12 = (df.subtipo.isin(['Avaliação de risco de queda da árvore', 'Retirada de árvore caída']) |
           df.subtipo.str.contains('Remoção')) & (idade <= 365) & df.cep.notna()
D['ouvidoria'] = dict(registros=int(df.ouvidoria.sum()), por_categoria=df[df.ouvidoria].categoria.value_counts().to_dict(),
                      na_fila_comlurb=int((fila & df.ouvidoria).sum()),
                      na_fila_por_categoria=df[fila & df.ouvidoria].categoria.value_counts().to_dict(),
                      no_risco_recente=int((risco12 & df.ouvidoria).sum()))
R['duplicados'] = D

# ---------------------------------------------------------------- 3. Completude
cols = ['data_fim', 'id_logradouro', 'numero_logradouro', 'latitude', 'latitude_usada', 'cep', 'cd_setor', 'justificativa_status']
R['vazios_pct'] = (df[cols].isna().mean() * 100).round(2).to_dict()
ano = df.ini.dt.year
R['por_ano'] = pd.DataFrame({'coord_original_pct': (df.latitude.notna().groupby(ano).mean() * 100).round(1),
                             'numero_valido_pct': (num_ok.groupby(ano).mean() * 100).round(1),
                             'cep_pct': (df.cep.notna().groupby(ano).mean() * 100).round(1)}).to_dict('index')
R['sem_local'] = dict(total=int(df.latitude_usada.isna().sum()), por_unidade=df[df.latitude_usada.isna()].u.value_counts().to_dict(),
                      pct_por_unidade=(df.latitude_usada.isna().groupby(df.u).mean() * 100).round(1).to_dict())
R['geocodificados'] = int((df.latitude_usada.notna() & df.latitude.isna()).sum())

# ---------------------------------------------------------------- 4. Validade
dur = df.fim - df.ini
fora = lambda la, lo: ~(la.between(*BBOX['lat']) & lo.between(*BBOX['lon']))
of = df.latitude.notna() & fora(df.latitude, df.longitude)
R['validade'] = dict(
    fim_antes_do_inicio=int((dur < pd.Timedelta(0)).sum()),
    fechado_no_mesmo_segundo=int((dur == pd.Timedelta(0)).sum()),
    fechado_no_mesmo_segundo_por_unidade=df[dur == pd.Timedelta(0)].u.value_counts().to_dict(),
    encerrado_sem_data_fim=df[df.situacao.eq('Encerrado') & df.fim.isna()].status.value_counts().to_dict(),
    nao_encerrado_com_data_fim=int((df.situacao.ne('Encerrado') & df.fim.notna()).sum()),
    coord_fora_do_municipio=int(of.sum()), coord_fora_pontos_distintos=int(df[of][['latitude', 'longitude']].drop_duplicates().shape[0]),
    coord_fora_com_cep=int((of & df.cep.notna()).sum()),
    numero_vazio=int(df.numero_logradouro.isna().sum()), numero_zero=int((df.numero_logradouro == 0).sum()),
    numero_acima_99999=int((df.numero_logradouro > 99999).sum()),
    dist_cep_mediana_m=round(1000 * df.dist_km_ao_cep.median()), dist_cep_acima_500m=int((df.dist_km_ao_cep > 0.5).sum()),
    dist_cep_acima_1km=int((df.dist_km_ao_cep > 1).sum()),
    subtipos_legados=int(df.subtipo.isin(['Árvore - Poda', 'Árvore - Remoção']).sum()),
    status_x_situacao_coerente=bool((df.groupby('status').situacao.nunique() == 1).all()))

# ---------------------------------------------------------------- 5. Valores atípicos
c = df[df.u.eq('COMLURB') & df.fim.notna()]
dd = (c.fim - c.ini).dt.total_seconds() / 86400
fech = df.fim.dt.normalize().value_counts()
massa = df.status.eq('Fechado com providências') & df.fim.dt.date.astype(str).isin(['2025-10-13', '2025-10-14']) & \
        (dur.dt.days > 180) & df.fam.eq('poda')
dia = df.groupby(['d', 'fam']).size().unstack(fill_value=0)
end = df[num_ok].groupby(['id_logradouro', 'numero_logradouro']).agg(n=('id_chamado', 'size'), rua=('cep_logradouro_ref', 'first'),
        bairro=('cep_bairro_ref', 'first'), ouvidoria=('ouvidoria', 'sum'), dias=('d', 'nunique'))
R['atipicos'] = dict(
    duracao_comlurb_dias=dict(mediana=round(dd.median(), 1), p90=round(dd.quantile(.9), 1), p99=round(dd.quantile(.99), 1), max=round(dd.max(), 1)),
    fechados_apos_2_anos=int((dd > 730).sum()),
    idade_pendentes_dias=dict(mediana=int((FIM_DADOS - df[df.status.eq('Pendente')].ini).dt.days.median()),
                              max=int((FIM_DADOS - df[df.status.eq('Pendente')].ini).dt.days.max())),
    fechamentos_por_dia_mediana=int(fech.median()), dias_com_mais_fechamentos={str(k.date()): int(v) for k, v in fech.head(3).items()},
    fechamento_em_massa_poda=int(massa.sum()),
    quedas_por_dia_media=round(dia.queda.mean(), 1), dias_com_mais_quedas={str(k.date()): int(v) for k, v in dia.queda.nlargest(3).items()},
    enderecos=len(end), enderecos_1_chamado_pct=round(100 * (end.n == 1).mean(), 1),
    enderecos_10_mais=int((end.n >= 10).sum()), enderecos_30_mais=int((end.n >= 30).sum()),
    enderecos_mais_chamados=end.sort_values('n', ascending=False).head(5).reset_index()[['rua', 'bairro', 'n', 'ouvidoria', 'dias']].to_dict('records'))
mens = pd.DataFrame({'abertos': df.groupby(df.ini.dt.to_period('M')).size(),
                     'fechados': df[df.fim.notna()].groupby(df.fim.dt.to_period('M')).size()}).fillna(0).astype(int)
os.makedirs(SAIDAS, exist_ok=True)
mens.index = mens.index.astype(str); mens.rename_axis('mes').to_csv(os.path.join(SAIDAS, 'qualidade_mensal.csv'))

# ---------------------------------------------------------------- 6. Efeito na nota por CEP
L = lambda v, cap: np.clip(np.log1p(v) / np.log1p(cap), 0, 1)
def local(x):
    """Endereço = logradouro + número válido; sem número, a coordenada (~10 m); sem nada, o próprio chamado."""
    ok = (x.numero_logradouro > 0) & (x.numero_logradouro <= 99999) & x.id_logradouro.notna()
    return pd.Series(np.where(ok, 'e' + x.id_logradouro.astype('Int64').astype(str) + '-' + x.numero_logradouro.astype('Int64').astype(str),
                     np.where(x.latitude.notna(), 'c' + x.latitude.round(4).astype(str) + ',' + x.longitude.round(4).astype(str),
                              'i' + x.id_chamado.astype(str))), index=x.index)
A = df[df.cep.notna()].copy(); A['cep'] = A.cep.astype('int64'); A['loc'] = local(A)
A['poda'] = A.subtipo.str.contains('Poda'); A['queda'] = A.fam.eq('queda')
A['rq'] = A.fam.isin(['risco', 'queda', 'remocao'])
A['mass'] = massa.reindex(A.index); A['pendnow'] = A.poda & A.status.eq('Pendente')
A['serv'] = A.categoria.eq('Serviço') | A.queda
VARIANTES = {'chamados (atual)': (False, False), 'endereços distintos': (True, False),
             'só pedidos de serviço': (False, True), 'endereços distintos e só serviço': (True, True)}

def sinais(T, enderecos, servico, passado):
    h = A[A.ini < T]
    if servico: h = h[h.serv]
    age = (T - h.ini).dt.days
    if passado:   # o que se sabia na data T (como em J07)
        abertoT = h.fim.isna() | (h.fim > T); lightT = h.pendnow | (h.mass & (h.fim > T))
        com = h.poda & abertoT & ~lightT & (age <= 730) & ~h.status.eq('Pendente')
    else:         # hoje (como em J02)
        lightT = h.pendnow; com = h.poda & h.status.isin(['Aberto', 'Em Andamento']) & (age <= 730)
    cnt = (lambda m: h[m].groupby('cep')['loc'].nunique()) if enderecos else (lambda m: h[m].groupby('cep').size())
    g = pd.DataFrame(index=A.cep.unique())
    g['com'] = cnt(com); g['light'] = cnt(h.poda & lightT); g['risco'] = cnt(h.rq & (age <= 365)); g['queda'] = cnt(h.queda & (age <= 365))
    g = g.fillna(0); g['esp'] = age[com].groupby(h.cep[com]).max(); g = g.fillna({'esp': 0})
    return g

def nota(g, prob):
    g = g.join(prob.rename('prob')).fillna({'prob': 0})
    g['nota'] = 25 * L(g.risco + g.queda, 12) + 15 * L(g.com, 8) + 40 * L(g.light, 12) + \
                10 * np.clip((g.prob - 0.07) / 0.48, 0, 1) + 10 * np.clip(g.esp / 365, 0, 1)
    return g[(g.com + g.light + g.risco) > 0].sort_values('nota', ascending=False)

prob = pd.read_pickle('cepg.pkl').prob if os.path.exists('cepg.pkl') else pd.Series(dtype=float)
hoje = {k: nota(sinais(FIM_DADOS, e, sv, False), prob) for k, (e, sv) in VARIANTES.items()}
ref = hoje['chamados (atual)']
E = {}
for k, r in hoje.items():
    j = ref[['nota']].join(r[['nota']], rsuffix='_v', how='outer').fillna(0); dif = j.nota - j.nota_v
    E[k] = dict(sinais_somados={c: int(sinais(FIM_DADOS, *VARIANTES[k], False)[c].sum()) for c in ['com', 'light', 'risco', 'queda']},
                ceps_ativos=len(r), ceps_com_nota_diferente=int((dif.abs() > 0.05).sum()),
                queda_media=round(dif.mean(), 2), maior_queda=round(dif.max(), 1),
                **{f'top{n}_em_comum': len(set(ref.index[:n]) & set(r.index[:n])) for n in [50, 200, 500, 1000]})
R['efeito_hoje'] = E
linhas = []
for T in ['2024-07-01', '2025-01-01', '2025-07-01']:
    T = pd.Timestamp(T); f = A[(A.ini >= T) & (A.ini < T + pd.Timedelta(days=365))]
    y = {'queda': f[f.queda].groupby('cep').size(), 'risco': f[f.rq].groupby('cep').size(),
         'light': f[f.poda & (f.pendnow | f.mass)].groupby('cep').size()}
    for k, (e, sv) in VARIANTES.items():
        g = nota(sinais(T, e, sv, True), pd.Series(dtype=float))   # sem o Modelo 1: igual em todas as variantes
        lin = dict(corte=str(T.date()), variante=k)
        for n in [200, 500, 1000]:
            for yk, yv in y.items():
                lin[f'{yk}@{n}'] = float((yv.reindex(g.index[:n], fill_value=0) > 0).mean())
        linhas.append(lin)
B = pd.DataFrame(linhas); B['acerto'] = B.filter(like='@').mean(axis=1)
R['teste_no_passado'] = dict(
    acerto_medio_3_cortes=(B.groupby('variante').acerto.mean() * 100).round(2).to_dict(),
    top200_2025={k: {c: round(100 * v, 1) for c, v in g[['queda@200', 'light@200', 'risco@200']].mean().items()}
                 for k, g in B[B.corte != '2024-07-01'].groupby('variante')},
    por_corte=B[['corte', 'variante', 'acerto']].round(4).to_dict('records'))

# ---------------------------------------------------------------- saídas
marc = df.loc[df.dup_dobro | df.dup_mesmo_dia | df.dup_sobreposto | df.ouvidoria | of,
              ['id_chamado', 'data_inicio', 'subtipo', 'status', 'u', 'categoria', 'id_logradouro', 'numero_logradouro', 'cep',
               'dup_dobro', 'dup_mesmo_dia', 'dup_sobreposto', 'ouvidoria']].assign(coord_fora=of)
marc.to_csv(os.path.join(SAIDAS, 'qualidade_chamados_marcados.csv'), index=False)
json.dump(R, open(os.path.join(SAIDAS, 'qualidade_resumo.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
print(json.dumps(R, ensure_ascii=False, indent=1, default=str))
