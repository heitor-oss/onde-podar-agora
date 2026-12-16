"""
Páginas do site · P01 — Página "Picos de chamados por CEP"
Tipo: principal

O que faz:
    Junta os resultados das etapas B, C, D, E, F e G no bloco de dados da página e grava
    picos-de-chamados.html a partir do modelo em pagina/picos_modelo.html. O texto da página
    não muda; os gráficos, tabelas, o total de chamados e as datas vêm dos dados do dia.

Lê:
    data.json (B09), alerta.json (C02), model_clima.json (C05), q1_out.json (D06),
    q2_summ.json, q2_map.json, q2_now.json (E02 a E04), q7_out.json (F04), t2_res.json,
    t3_terc.json, t3_bairro.json (G02, G03), clima.pkl (A03), cityday2.pkl (C02), pagina/picos_modelo.html
Grava:
    saidas/site/picos-de-chamados.html
Usado em:
    Site (aba Picos de chamados).
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _comum import *   # caminhos das pastas e arquivos; passa a trabalhar na pasta trabalho/

import json
import pandas as pd

L = lambda f: json.load(open(f, encoding='utf-8'))
d = L('data.json')                               # peaks, bg, curves, selfc, prof, lr, city, kpi (B09)
w = pd.read_pickle('clima.pkl')
c2 = pd.read_pickle('cityday2.pkl')              # clima do dia ou da véspera, o maior (C02)
for e in d['city']['storm']:                     # clima de cada temporal (para os rótulos do gráfico)
    t = pd.Timestamp(e['dia'])
    if t in c2.index:
        e['chuva'] = round(float(c2.at[t, 'chuva_media_2d']), 1)
        e['chuva_h'] = round(float(c2.at[t, 'chuva_hora_max_2d']), 1)
        e['rajada'] = int(round(float(c2.at[t, 'rajada_max_2d'])))
d['lrw'] = L('model_clima.json')
d['alerta'] = L('alerta.json')
d['q1'] = L('q1_out.json')
d['q2'] = L('q2_summ.json')
d['q2now'] = L('q2_now.json')
d['q2map'] = L('q2_map.json')
d['q7'] = L('q7_out.json')
b = pd.DataFrame(L('t3_bairro.json')).sort_values('razao')
b = pd.concat([b.head(10), b.tail(8)])           # os 10 que pedem menos e os 8 que pedem mais que o esperado
b = b[['bairro', 'razao', 'pedidos', 'esperado', 'quedas', 'q100']].round(3)
b[['pedidos', 'quedas']] = b[['pedidos', 'quedas']].astype(int)
d['tree'] = dict(res=L('t2_res.json'), terc=L('t3_terc.json'), bairros=b.to_dict('records'))

MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
fim = pd.Timestamp(DATA_FIM)
n = d['kpi']['chamados']
pagina = open(os.path.join(RAIZ, 'pagina', 'picos_modelo.html'), encoding='utf-8').read()
dados = json.dumps(d, ensure_ascii=False, separators=(',', ':'), default=float).replace('</', '<\\/')
pagina = (pagina.replace('__FIM_MES__', f'{MESES[fim.month - 1]}/{fim.year}')
          .replace('__N_CHAMADOS__', f'{n:,}'.replace(',', '.'))
          .replace('__FIM_DATA__', fim.strftime('%d/%m/%Y')).replace('__FIM_ISO__', str(fim.date()))
          .replace('__CLIMA_FIM_ISO__', str(w.chuva_media.dropna().index.max().date()))
          .replace('window.__DATA__=__DATA__;', 'window.__DATA__=' + dados + ';'))
assert '__FIM_' not in pagina and '__N_CHAMADOS__' not in pagina
os.makedirs(os.path.join(SAIDAS, 'site'), exist_ok=True)
open(os.path.join(SAIDAS, 'site', 'picos-de-chamados.html'), 'w', encoding='utf-8').write(pagina)
print('página:', os.path.join(SAIDAS, 'site', 'picos-de-chamados.html'), f'({len(pagina) / 1e6:.2f} MB)', '| chamados:', n)
