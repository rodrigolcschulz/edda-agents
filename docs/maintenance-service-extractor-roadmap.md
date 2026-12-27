# Roadmap: extractor de serviços de manutenção automotiva

## Objetivo

Receber relatos em texto, áudio ou imagem e retornar os serviços de manutenção
identificados em um formato estruturado, com evidências do relato e sem
inventar dados ausentes. O primeiro caso de referência está em
`data/16_12_26_ar.md`.

## Divisão de responsabilidades

| Componente | Responsabilidade |
| --- | --- |
| App | Upload de arquivos, entrada de texto, revisão e correção do resultado. |
| Backend desta plataforma | Validar e armazenar uploads, gerenciar artifacts, expor contratos, chamar o workflow e persistir execução/resultado. |
| Workflow LangGraph de extração | Encaminhar por modalidade, transcrever/interpretar a mídia, extrair serviços e indicar incertezas. |
| Tools | Executar capacidades focadas, como speech-to-text e OCR. Não substituem a etapa de extração semântica. |

O workflow recebe referências seguras de artifacts, não caminhos locais fornecidos
por clientes. O schema de resultado é o contrato entre workflow e backend.

## Roadmap priorizado

### P0 — Contrato de extração

- [x] Definir modelos Pydantic para serviços e resultado da extração.
- [x] Representar evidência textual, custo total e custo individual opcional.
- [x] Permitir campos desconhecidos e sinalizar revisão sem obrigar o modelo a inferir.
- [x] Testar o relato de referência, incluindo que R$ 650 é o total e não deve ser dividido entre serviços.
- [x] Incluir no contrato a data da manutenção e os dados do veículo mencionados, como modelo, ano e placa, todos opcionais quando ausentes.
- [x] Testar a extração desses dados no relato de referência sem inferir informações que não estejam no texto.

**Concluído quando:** os modelos Pydantic validam serviços, custos, data e identificação do veículo sem texto livre ambíguo, preservando campos desconhecidos e rejeitando valores fora do contrato.

### P1 — Upload e ciclo de vida de artifacts (backend)

- [x] Generalizar a ingestão para texto, áudio e imagem, com limite de tamanho e validação de tipo/conteúdo.
- [x] Persistir o arquivo original e metadados; disponibilizar leitura controlada do artifact por ID.
- [x] Limpar arquivos temporários mesmo em falhas e não aceitar caminhos arbitrários do cliente.
- [x] Manter a transcrição de áudio existente compatível com o novo fluxo.

**Concluído quando:** entradas de texto, áudio e imagem são validadas e persistidas; o backend consegue recuperar conteúdo pelo ID do artifact, sem depender de caminhos do filesystem fornecidos pelo cliente.

### P2 — Workflow de extração (LangGraph)

- [x] Definir um grafo com normalização da entrada, extração, validação e saída estruturada.
- [x] Rota de áudio: chamar a tool de transcrição existente e preservar a referência ao arquivo de origem.
- [x] Rota de imagem: usar um modelo com visão ou OCR conforme o tipo de imagem e as capacidades disponíveis.
- [x] Rota de texto: enviar o texto diretamente à extração.
- [x] Incluir evidência por serviço, valores somente quando explícitos e sinalização de revisão para ambiguidades.
- [x] Tratar erros de modalidade e saídas inválidas explicitamente.

**Concluído quando:** as três modalidades produzem o contrato P0 e casos ambíguos não viram fatos inventados.

### P3 — Integração de execução (backend)

- [ ] Expor uma operação de extração que invoque o workflow e valide sua resposta com o contrato P0.
- [ ] Expor o resultado estruturado por uma API de domínio, com contrato versionado e adequado para consumo por sistemas externos de histórico de veículos.
- [ ] Associar artifacts de entrada/saída, status, erros e traces ao run.
- [ ] Definir timeout e tamanho máximo de resposta para execução síncrona.
- [ ] Documentar autenticação e formato de requisição/resposta para clientes externos; retornar identificador do run e resultado validado, com erros explícitos.
- [ ] Evitar duplicar no backend a lógica de negócio que pertence ao grafo.

**Concluído quando:** um cliente interno ou externo consegue solicitar uma extração pela API e recebe o resultado validado — incluindo serviços, custos, data e veículo quando disponíveis — ou um erro explícito, com histórico rastreável. O sistema externo pode então persistir e apresentar esses dados como histórico do veículo.

### P4 — Interface (app)

- [ ] Suportar entrada textual, upload de áudio e upload de imagem.
- [ ] Mostrar estado de processamento, resultado estruturado, evidências e alertas de revisão.
- [ ] Permitir correção humana antes de exportar ou persistir o resultado final.
- [ ] Preservar a entrada original associada ao resultado.

**Concluído quando:** um usuário consegue enviar cada modalidade e revisar/corrigir a saída sem inspecionar logs.

### P5 — Avaliação e operação

- [ ] Criar dataset de avaliação anonimizado com texto, transcrições e imagens representativas.
- [ ] Medir identificação dos serviços, valores/moeda, data e dados do veículo, evidências e alucinações.
- [ ] Adicionar testes de integração sem depender de chamadas reais a modelos pagos.
- [ ] Avaliar execução assíncrona, retries, autenticação, retenção e isolamento por usuário antes de produção.

**Concluído quando:** mudanças no prompt/modelo podem ser comparadas contra uma baseline e falhas operacionais são observáveis.

## Contrato de saída

O backend mantém o contrato em `backend/app/models/maintenance.py`. Campos
importantes:

- `services`: serviços identificados; cada item inclui descrição e evidência.
- `amount`: opcional por serviço e preenchido somente se o relato atribuir um valor àquele serviço.
- `total_amount` e `currency`: custo total explicitamente mencionado.
- `maintenance_date`: data da manutenção em formato ISO (`YYYY-MM-DD`), opcional.
- `vehicle`: identificação opcional do veículo com `model`, `year` e `license_plate`; campos não mencionados permanecem ausentes.
- `needs_review` e `review_reasons`: incertezas que precisam de confirmação.

Na referência, válvulas de carga, carga de gás e óleo PAG100 são serviços/insumos
distintos. O custo informado é R$ 650 no total; o relato não informa valores
individuais. Também informa manutenção de um HB20x 2017, placa QAG72C2, em
16/12/26; esses dados devem ser preservados no resultado estruturado.

## Integração futura com app de histórico de veículos

O backend de agentes será responsável por receber a entrada, executar o
workflow, validar a extração e disponibilizar o resultado pela API. Um app em
outro repositório poderá consumir esse contrato para gravar e exibir o histórico
dos veículos; não deve depender de importação direta de código deste repositório.
O app externo será responsável pela persistência do histórico e por eventuais
correções confirmadas pelo usuário. A API deve distinguir dados extraídos de
dados revisados e não tratar campos ausentes ou incertos como fatos.

## Estado atual relevante

- `POST /v1/artifacts` recebe áudio (WAV, MP3, OGG, Opus) ou imagem (PNG, JPEG, WebP), com limite de 25 MiB, validação de extensão, MIME type e assinatura do conteúdo; retorna o ID do artifact persistido.
- `POST /v1/artifacts/text` persiste texto UTF-8 de até 1 MiB e retorna o ID do artifact.
- `POST /v1/tools/transcribe` mantém a transcrição de áudio e a resposta existente, além de continuar associando o artifact de origem quando o object storage está configurado.
- `build_maintenance_extraction_graph` em `backend/app/graph/maintenance_extraction.py` normaliza texto ou artifact ID, roteia áudio para transcrição e imagem para um modelo de visão, valida o JSON contra o contrato P0 e mantém o ID do artifact de origem no estado de saída.
- `OllamaModel.generate_with_image` oferece entrada multimodal local para modelos de visão compatíveis; o workflow recebe os modelos por dependência injetada e não faz chamadas reais durante os testes.
- Evidências textuais, valores, data e dados do veículo são verificados contra a transcrição/texto. Para imagens, a extração depende da capacidade do modelo de visão e as ambiguidades devem ser sinalizadas para revisão.
- `ArtifactStore` persiste uploads em object storage e metadados no Postgres, com leitura interna controlada por ID, usada pelo grafo de extração.
- `POST /v1/workflows/run` executa workflows lineares e recebe input JSON; o app atual oferece upload de áudio, mas não imagem.
- O executor linear existente e o grafo de extração são responsabilidades distintas: o grafo de domínio pode evoluir sem mover regras de extração para a UI.
