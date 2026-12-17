"""
Como os chamados são contados nos sinais da nota por CEP (J02 hoje; J07 e J11 nas datas passadas).

PODA_CONTAGEM (variável de ambiente):
    enderecos_servico  (padrão) cada número da rua (endereço) conta uma vez por sinal, e só entram pedidos de
                       serviço e quedas do COR: registros da Ouvidoria (reclamação, crítica,
                       informação, elogio, sugestão) ficam de fora. É a correção recomendada pelo
                       relatório de qualidade (K01): acerta o mesmo no passado e evita contar a
                       mesma árvore várias vezes.
    chamados           a contagem da primeira versão: cada chamado conta uma vez.
    enderecos, servico só uma das duas mudanças.

Endereço = logradouro + número válido (1 a 99.999); sem número, a coordenada arredondada
(~10 m); sem nada, o próprio chamado.
"""
import os
import numpy as np
import pandas as pd

CONTAGEM = os.environ.get('PODA_CONTAGEM', 'enderecos_servico')


def local(x):
    ok = (x.numero_logradouro > 0) & (x.numero_logradouro <= 99999) & x.id_logradouro.notna()
    return pd.Series(np.where(ok, 'e' + x.id_logradouro.astype('Int64').astype(str) + '-' + x.numero_logradouro.astype('Int64').astype(str),
                     np.where(x.latitude.notna(), 'c' + x.latitude.round(4).astype(str) + ',' + x.longitude.round(4).astype(str),
                              'i' + x.id_chamado.astype(str))), index=x.index)


def preparar(df):
    """Acrescenta as colunas _loc (endereço) e _serv (pedido de serviço ou queda)."""
    df = df.copy()
    df['_loc'] = local(df)
    df['_serv'] = df.categoria.eq('Serviço') | df.subtipo.eq('Retirada de árvore caída')
    return df


def filtrar(h):
    return h[h._serv] if 'servico' in CONTAGEM else h


def contador(h):
    """Função que conta, por CEP, os chamados de h que passam numa máscara."""
    if 'enderecos' in CONTAGEM:
        return lambda m: h[m].groupby('cep')['_loc'].nunique()
    return lambda m: h[m].groupby('cep').size()
