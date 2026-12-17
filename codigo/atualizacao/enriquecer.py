"""
Atualização diária · Enriquecimento dos chamados novos

O que faz:
    Os chamados que vêm do BigQuery trazem endereço (logradouro e número) e, às vezes,
    coordenada, mas não trazem CEP nem setor censitário. Este módulo completa cada chamado
    com o mesmo conjunto de colunas dos 4 arquivos originais (latitude_usada, longitude_usada,
    cd_setor, cep, cep_logradouro_ref, cep_bairro_ref, dist_km_ao_cep):

    1. Chamado que já estava na base original: usa exatamente o enriquecimento de lá.
    2. Coordenada: a do próprio chamado; senão, a do mesmo endereço em outro chamado;
       senão, interpolada pelo número entre os dois endereços conhecidos mais próximos
       da mesma rua; senão (sem número), o ponto mediano da rua.
    3. CEP: endereço sem coordenada própria usa o CEP do número conhecido mais próximo do
       mesmo lado da rua; os demais, o do ponto de CEP mais próximo, como na base original (os pontos de CEP são
       reconstruídos a partir das distâncias guardadas em dist_km_ao_cep). Setor: o do
       ponto de referência mais próximo (até 1 km).
    4. Nome de rua e bairro do CEP: os mais comuns daquele CEP na base original.

    Chamados sem rua conhecida e sem coordenada ficam sem local, como na base original.

Lê:
    referencia/chamados.csv.gz, referencia/pontos.csv.gz, referencia/ceps.csv.gz
    (criados uma vez por montar_referencia(), a partir dos 4 arquivos originais)
"""
import os
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

AQUI = os.path.dirname(os.path.abspath(__file__))
REF = os.path.join(AQUI, 'referencia')
COLS_ENR = ['latitude_usada', 'longitude_usada', 'cd_setor', 'cep', 'cep_logradouro_ref', 'cep_bairro_ref', 'dist_km_ao_cep']
RAIO_KM = 1.0
KM_LAT, KM_LON = 110.574, 111.320 * np.cos(np.radians(22.9))   # km por grau no Rio


def _num_ok(x):
    return (x.numero_logradouro > 0) & (x.numero_logradouro <= 99999) & x.id_logradouro.notna()


def montar_referencia(base, pasta=REF):
    """Cria as tabelas de referência a partir da base já enriquecida (os 4 arquivos)."""
    os.makedirs(pasta, exist_ok=True)
    # todos os chamados da base original, inclusive os que ficaram sem local (continuam sem local)
    base[['id_chamado'] + COLS_ENR].to_csv(os.path.join(pasta, 'chamados.csv.gz'), index=False, compression='gzip')
    b = base[base.latitude_usada.notna() & base.cep.notna()].copy()
    ok = _num_ok(b)
    pts = (b.assign(num=np.where(ok, b.numero_logradouro, np.nan))
           .groupby(['latitude_usada', 'longitude_usada'], as_index=False)
           .agg(id_logradouro=('id_logradouro', 'first'), num=('num', 'first'), cep=('cep', 'first'), cd_setor=('cd_setor', 'first')))
    pts.to_csv(os.path.join(pasta, 'pontos.csv.gz'), index=False, compression='gzip')
    ceps = (b.groupby('cep').agg(cep_logradouro_ref=('cep_logradouro_ref', lambda s: s.mode().iat[0] if s.notna().any() else None),
                                 cep_bairro_ref=('cep_bairro_ref', lambda s: s.mode().iat[0] if s.notna().any() else None))
            .reset_index())
    ceps = ceps.merge(pontos_de_cep(b), on='cep', how='left')
    ceps.to_csv(os.path.join(pasta, 'ceps.csv.gz'), index=False, compression='gzip')
    return len(b), len(pts), len(ceps)


def pontos_de_cep(b):
    """Reconstrói o ponto de cada CEP. Na base original, cada chamado recebeu o CEP cujo ponto
    estava mais perto, e dist_km_ao_cep guarda essa distância. Com vários chamados do mesmo CEP
    (coordenada e distância), o ponto sai por mínimos quadrados: minimiza a soma de
    (|chamado - ponto| - distância)², pelo método de Gauss-Newton."""
    b = b[b.dist_km_ao_cep.notna() & b.latitude_usada.between(-23.2, -22.6) & b.longitude_usada.between(-43.9, -43.0)]
    b = b.drop_duplicates(['cep', 'latitude_usada', 'longitude_usada']).sort_values('cep', kind='stable')
    X, Y, D = (b.latitude_usada * KM_LAT).to_numpy(), (b.longitude_usada * KM_LON).to_numpy(), b.dist_km_ao_cep.to_numpy()
    u, ini, cnt = np.unique(b.cep.to_numpy(), return_index=True, return_counts=True)
    P = np.zeros((len(u), 2))
    for k, (s, n) in enumerate(zip(ini, cnt)):
        x, y, d = X[s:s + n], Y[s:s + n], D[s:s + n]
        px, py = x.mean(), y.mean()
        for _ in range(30 if n > 1 else 0):
            dx, dy = px - x, py - y
            r = np.hypot(dx, dy) + 1e-9
            J = np.c_[dx / r, dy / r]
            passo = np.linalg.solve(J.T @ J + 1e-6 * np.eye(2), J.T @ (r - d))
            px, py = px - passo[0], py - passo[1]
            if np.hypot(*passo) < 1e-5:
                break
        P[k] = (px, py)
    return pd.DataFrame({'cep': u, 'lat_cep': P[:, 0] / KM_LAT, 'lon_cep': P[:, 1] / KM_LON, 'n_pontos': cnt})


class Enriquecedor:
    def __init__(self, pasta=REF, excluir_pontos=None):
        self.cham = pd.read_csv(os.path.join(pasta, 'chamados.csv.gz'), dtype={'cd_setor': 'Int64', 'cep': 'Int64'}).set_index('id_chamado')
        p = pd.read_csv(os.path.join(pasta, 'pontos.csv.gz'), dtype={'cd_setor': 'Int64', 'cep': 'Int64'})
        if excluir_pontos is not None:
            p = p[~excluir_pontos(p)]
        self.pontos = p.reset_index(drop=True)
        self.arvore = cKDTree(np.c_[p.latitude_usada * KM_LAT, p.longitude_usada * KM_LON])
        self.ceps = pd.read_csv(os.path.join(pasta, 'ceps.csv.gz'), dtype={'cep': 'Int64'}).set_index('cep')
        c = self.ceps[self.ceps.lat_cep.notna()]
        self.cep_ids = c.index.to_numpy(dtype=float)
        self.arvore_cep = cKDTree(np.c_[c.lat_cep * KM_LAT, c.lon_cep * KM_LON])
        q = p[p.num.notna() & p.id_logradouro.notna()]
        self.endereco = {(int(l), int(n)): (la, lo) for l, n, la, lo in zip(q.id_logradouro, q.num, q.latitude_usada, q.longitude_usada)}
        self.rua = {int(l): g.sort_values('num')[['num', 'latitude_usada', 'longitude_usada']].to_numpy() for l, g in q.groupby('id_logradouro')}
        q2 = q[q.cep.notna()].assign(par=lambda t: t.num % 2)
        self.rua_lado = {(int(l), int(par)): g.sort_values('num')[['num', 'cep']].to_numpy(dtype=float) for (l, par), g in q2.groupby(['id_logradouro', 'par'])}
        r = p[p.id_logradouro.notna()].groupby('id_logradouro')[['latitude_usada', 'longitude_usada']].median()
        self.centro_rua = {int(l): (a, o) for l, (a, o) in zip(r.index, r.to_numpy())}

    def _coordenada(self, lg, num, lat, lon):
        if pd.notna(lat) and pd.notna(lon) and -23.2 < lat < -22.6 and -43.9 < lon < -43.0:
            return lat, lon, 'propria'
        if pd.isna(lg):
            return np.nan, np.nan, 'sem_local'
        lg = int(lg)
        if pd.notna(num) and 0 < num <= 99999:
            n = int(num)
            if (lg, n) in self.endereco:
                return (*self.endereco[(lg, n)], 'endereco')
            a = self.rua.get(lg)
            if a is not None and len(a):
                i = np.searchsorted(a[:, 0], n)
                if 0 < i < len(a):
                    (n0, la0, lo0), (n1, la1, lo1) = a[i - 1], a[i]
                    t = (n - n0) / (n1 - n0) if n1 > n0 else 0.5
                    return la0 + t * (la1 - la0), lo0 + t * (lo1 - lo0), 'interpolado'
                j = 0 if i == 0 else len(a) - 1
                return a[j, 1], a[j, 2], 'ponta_da_rua'
        if lg in self.centro_rua:
            return (*self.centro_rua[lg], 'centro_da_rua')
        return np.nan, np.nan, 'sem_local'

    def enriquecer(self, df):
        """Devolve df com as colunas de enriquecimento e a coluna 'origem_local'."""
        df = df.drop(columns=[c for c in COLS_ENR if c in df.columns]).copy()
        out = pd.DataFrame(index=df.index, columns=COLS_ENR + ['origem_local'], dtype=object)
        # no BigQuery o id_chamado vem como texto; na referência, como número
        ids = pd.to_numeric(df.id_chamado, errors='coerce')
        conhecidos = ids.isin(self.cham.index).to_numpy()
        if conhecidos.any():
            ref = self.cham.loc[ids[conhecidos].astype('int64')]
            for c in COLS_ENR:
                out.loc[conhecidos, c] = ref[c].to_numpy(dtype=object)
            out.loc[conhecidos, 'origem_local'] = 'base_original'
        novos = ~conhecidos
        if novos.any():
            x = df[novos]
            res = [self._coordenada(lg, n, la, lo) for lg, n, la, lo in
                   zip(x.id_logradouro, x.numero_logradouro, x.latitude, x.longitude)]
            la, lo, org = map(np.array, zip(*res))
            la, lo = la.astype(float), lo.astype(float)
            ok = ~np.isnan(la)
            dist, idx = np.full(len(la), np.inf), np.zeros(len(la), dtype=int)
            if ok.any():
                d, i = self.arvore.query(np.c_[la[ok] * KM_LAT, lo[ok] * KM_LON])
                dist[ok], idx[ok] = d, i
            perto = ok & (dist <= RAIO_KM)
            p = self.pontos.iloc[idx]
            dc, ic = np.full(len(la), np.nan), np.zeros(len(la), dtype=int)
            if ok.any():
                dc[ok], ic[ok] = self.arvore_cep.query(np.c_[la[ok] * KM_LAT, lo[ok] * KM_LON])
            # CEP: o do mesmo ponto, se ele já existe na referência; senão, o do ponto de CEP mais próximo
            cep = np.where(perto & (dist < 0.005), p.cep.to_numpy(dtype=float, na_value=np.nan), self.cep_ids[ic])
            # sem coordenada própria e endereço novo: o CEP do número conhecido mais próximo, do mesmo
            # lado da rua (mesma paridade), acerta mais que o ponto interpolado
            for j in np.flatnonzero(np.isin(org, ['interpolado', 'ponta_da_rua'])):
                a = self.rua_lado.get((int(x.id_logradouro.iat[j]), int(x.numero_logradouro.iat[j]) % 2))
                if a is not None and len(a):
                    cep[j] = a[np.argmin(np.abs(a[:, 0] - x.numero_logradouro.iat[j])), 1]
            cep = np.where(perto, cep, np.nan)
            ref = self.ceps.reindex(pd.array(cep).astype('Int64'))
            out.loc[novos, 'latitude_usada'] = np.where(perto, la, np.nan)
            out.loc[novos, 'longitude_usada'] = np.where(perto, lo, np.nan)
            out.loc[novos, 'cep'] = cep
            out.loc[novos, 'cd_setor'] = np.where(perto, p.cd_setor.to_numpy(dtype=float, na_value=np.nan), np.nan)
            out.loc[novos, 'dist_km_ao_cep'] = np.where(perto, dc, np.nan)
            out.loc[novos, 'cep_logradouro_ref'] = np.where(perto, ref.cep_logradouro_ref.to_numpy(dtype=object), None)
            out.loc[novos, 'cep_bairro_ref'] = np.where(perto, ref.cep_bairro_ref.to_numpy(dtype=object), None)
            out.loc[novos, 'origem_local'] = np.where(perto, org, 'sem_local')
        for c in ['latitude_usada', 'longitude_usada', 'cep', 'cd_setor', 'dist_km_ao_cep']:
            out[c] = pd.to_numeric(out[c], errors='coerce')
        return pd.concat([df, out], axis=1)
