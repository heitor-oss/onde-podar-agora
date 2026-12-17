# Atualização diária do site

Todo dia, às 6h17 de Brasília, o GitHub roda a atualização do site sozinho. São quatro passos:

1. **Coleta.** Baixa os chamados de manejo arbóreo e de poda da base pública do 1746 no BigQuery da Prefeitura (`datario.adm_central_atendimento_1746.chamado`), desde jan/2021. Junto vêm os cadastros de bairros e ruas do data.rio e, do Open-Meteo, a chuva e o vento dos dias novos.
2. **Enriquecimento.** Completa cada chamado novo com coordenada, CEP e setor censitário (detalhes abaixo).
3. **Etapas.** Roda todas as etapas do pacote (`codigo/rodar_tudo.py --site`), com a data do último chamado como data de referência. A nota usa a contagem corrigida pelo relatório de qualidade: cada número da rua conta uma vez, e os registros da Ouvidoria ficam de fora.
4. **Publicação.** Grava as três páginas na raiz do repositório e faz o commit "Atualização diária: dados até …". O GitHub Pages publica em seguida.

A fonte chega com uns 2 dias de atraso, então o site mostra os chamados até 2 dias atrás. O arquivo [`dados/atualizacao.json`](../../dados/atualizacao.json) registra cada atualização: até que dia vão os dados, quantos chamados entraram e como cada chamado novo foi localizado.

## Como configurar (uma vez só)

A coleta precisa de um projeto no Google Cloud. Ele só é usado para "pagar" as consultas. O sandbox gratuito do BigQuery basta: 1 TB de consulta por mês, sem cartão. Cada execução lê poucos GB.

1. **Projeto.** O projeto usado é o `teste-508421`. Para usar outro, crie um em <https://console.cloud.google.com/bigquery> e anote o **ID do projeto**.
2. **Criar a conta de serviço.** No mesmo projeto, abra **IAM e administrador › Contas de serviço**.
   1. Clique em **Criar conta de serviço**, dê um nome (por exemplo, `atualizacao-site`) e o papel **Usuário de jobs do BigQuery** (`BigQuery Job User`).
   2. Na conta criada, abra **Chaves › Adicionar chave › Criar nova chave › JSON**. O navegador baixa um arquivo `.json`.
   3. Guarde esse arquivo com cuidado e não o coloque no repositório: ele dá acesso ao projeto.
3. **Guardar a chave no GitHub.** No repositório, abra **Settings › Secrets and variables › Actions › New repository secret** e crie o segredo `GCP_SA_KEY` com o conteúdo inteiro do arquivo `.json`. O ID do projeto (`teste-508421`) já está no arquivo da atualização; para usar outro projeto, crie também o segredo `GCP_PROJECT` com o ID dele.
4. **Permitir que a atualização grave no repositório.** Em **Settings › Actions › General › Workflow permissions**, marque **Read and write permissions**.
5. **Testar.** Abra **Actions › Atualizar o site › Run workflow**. Em uns 15 minutos o commit aparece, e o site muda logo depois.

Se uma execução falhar, o GitHub avisa por e-mail. O site continua com as páginas do último dia que deu certo. Os registros de cada etapa ficam em **Actions**, no item da execução (artefato `registros-das-etapas`).

## Enriquecimento dos chamados novos

A base do BigQuery não traz CEP nem setor censitário. O módulo `enriquecer.py` completa essas informações a partir da base original, guardada em `referencia/`:

| O quê | Como |
| --- | --- |
| Chamado que já estava na base original | usa exatamente o CEP, o setor e a coordenada de lá |
| Coordenada | a do próprio chamado; senão, a do mesmo endereço em outro chamado; senão, interpolada pelo número entre os endereços conhecidos da mesma rua |
| CEP | o do ponto de CEP mais próximo, como na base original. Os pontos de CEP são reconstruídos a partir das distâncias guardadas em `dist_km_ao_cep`. Endereço sem coordenada própria usa o CEP do número conhecido mais próximo do mesmo lado da rua |
| Setor censitário | o do ponto conhecido mais próximo (até 1 km) |

**Teste:** os chamados de jul a set/2026 foram tratados como se fossem novos, com a referência montada só com os anteriores.

- **83%** receberam o mesmo CEP da base original.
- Com coordenada própria, **95%** receberam o mesmo CEP.
- Os demais caem quase sempre num CEP vizinho.

## O que se atualiza e o que fica fixo

- **Onde podar agora:** a lista de CEPs, as notas, as áreas de 150 m e o mapa se atualizam todo dia. As tabelas de validação no texto (faixas de nota, comparação de pesos) ficam fixas. Elas medem o método em datas de 2024 e 2025, que não mudam.
- **Picos de chamados:** gráficos, tabelas, total de chamados e datas se atualizam. Os números citados no texto são da análise com dados até 20/09/2026.
- **Painel 1746:** as contas por bairro, mês, rua e subtipo se atualizam. A chuva por bairro vai só até dez/2024, porque os pluviômetros do Alerta Rio na base do data.rio param aí.
- **Modelo 1:** é treinado de novo a cada execução, com as mesmas datas de treino (jul/2023 e jan/2024). A previsão usa a data do dia.

## Rodar à mão

```bash
pip install -r codigo/atualizacao/requirements.txt

# com BigQuery (precisa de GOOGLE_APPLICATION_CREDENTIALS e GCP_PROJECT)
python codigo/atualizacao/rodar_diario.py

# teste sem BigQuery, com os 4 arquivos originais numa pasta
python codigo/atualizacao/rodar_diario.py --local PASTA --sem-clima --nao-copiar
```

A opção `--ate AAAA-MM-DD` simula a base como ela estava num dia passado. `PODA_CONTAGEM=chamados` volta à contagem da primeira versão da nota.
