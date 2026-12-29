# Roadmap: workflow de extração de manutenção automotiva

## Objetivo

Receber relatos em texto, áudio ou imagem e retornar os serviços de manutenção
identificados em um formato estruturado, com evidências do relato e sem
inventar dados ausentes. O primeiro caso de referência está em
`data/16_12_26_ar.md`.

Este documento descreve um **workflow de domínio e caso de referência**, não
uma capacidade exclusiva que deva ser incorporada ao núcleo da plataforma. A
plataforma deve permitir que outros domínios reutilizem a ingestão de artifacts,
os processadores multimodais, a extração estruturada e a validação, combinando-os
em workflows próprios.

## Divisão de responsabilidades

| Componente | Responsabilidade |
| --- | --- |
| Plataforma | Validar e armazenar artifacts, expor capacidades reutilizáveis, executar workflows versionados e persistir runs, artifacts e traces. |
| Processadores multimodais | Executar capacidades focadas, como speech-to-text, OCR ou análise visual, e produzir saídas tipadas com referência à origem. Não definem regras de negócio. |
| Workflow de manutenção | Compor processadores e extração estruturada para identificar serviços, aplicar o contrato de manutenção e sinalizar incertezas. |
| App/cliente | Enviar texto ou artifacts, apresentar o resultado e permitir revisão/correção humana. |

Workflows recebem referências seguras de artifacts, não caminhos locais fornecidos
por clientes. O schema de manutenção é o contrato deste workflow e de seus
consumidores; não deve ser imposto a outros domínios.

## Direção arquitetural: separar capacidade de domínio

O desenho-alvo tem quatro camadas:

1. **Artifacts e entrada:** receber texto ou arquivos validados, armazenar o
   original e fornecer referências seguras, metadados e proveniência.
2. **Processamento por modalidade:** selecionar capacidades apropriadas à
   entrada — por exemplo, transcrição para áudio, OCR para conteúdo textual em
   imagens/documentos ou análise visual quando o layout e o conteúdo visual
   importam. Preservar a relação entre a saída processada e o artifact original.
3. **Extração estruturada reutilizável:** aplicar uma tarefa configurada com
   instruções, schema de saída e política de evidências. A tarefa é reutilizável;
   o schema e as regras de validação continuam sendo específicos do domínio.
4. **Workflow de domínio:** declarar a sequência de processamento, extração,
   validação, revisão humana e saída. Manutenção automotiva é uma definição
   versionada desse tipo.

Não se deve forçar todas as modalidades a virar texto simples quando isso
descarta informação útil. Também não se deve criar um schema universal de negócio:
reutiliza-se a capacidade de extração estruturada, não o contrato de manutenção.

### Estado atual e acoplamentos a remover

- A API de artifacts já aceita texto, áudio e imagem, mas somente para os tipos e
  limites documentados neste arquivo; isso não significa suporte universal a
  qualquer mídia ou formato.
- A transcrição de áudio já existe como tool reutilizável em
  `POST /v1/tools/transcribe`.
- `normalize_artifact` em `backend/app/processors/artifacts.py` resolve e
  normaliza a modalidade antes de qualquer regra de negócio.
- `ProcessorRegistry` registra adapters reutilizáveis. A transcrição é
  implementada por `AudioTranscriptionProcessor`; o mesmo objeto atende
  `POST /v1/tools/transcribe` e o workflow.
- `VisionModelProcessor` separa a chamada multimodal do workflow. O workflow
  fornece uma instrução genérica de leitura; prompts, contrato e validação de
  manutenção permanecem no workflow de domínio. Ainda não há backend OCR
  dedicado: imagens usam o processor de visão para transcrever texto legível.
- O workflow versionado de manutenção usa `artifacts.to_text` para normalizar
  texto, transcrever áudio ou ler texto de imagem, seguido por um agent de
  extração e um tool de validação de domínio.
- `POST /v1/maintenance/extractions` continua como fachada compatível para o
  workflow, mantendo o contrato de resposta `1.0`.
- `POST /v1/workflows/run` executa apenas um caminho linear com nós `agent` e
  `tool`. Os contratos JSON Schema são validados no input do workflow e dos
  nós, e no output dos nós; referências estáticas a `input` ou a nós anteriores
  são verificadas antes da execução. Ainda não há nós específicos de processor,
  transformação, validação ou revisão humana.

### Plano de desacoplamento

1. **Definir contratos de processamento reutilizáveis**
   - [x] Definir entradas e saídas tipadas para processadores, incluindo
     `artifact_id` de origem, tipo de conteúdo e metadados relevantes.
   - [x] Definir como transcrições, texto OCR e resultados de análise visual
     preservam evidências e proveniência do artifact original.
   - [x] Manter os limites de formato, tamanho, privacidade e acesso no artifact
     store/API, sem duplicar validações de upload em cada workflow.
2. **Expor processadores como capacidades independentes**
   - [x] Manter transcrição como capacidade reutilizável e separar OCR/análise
     visual da lógica de manutenção.
   - [x] Separar a seleção/normalização de modalidade das instruções de
     extração de negócio.
   - [x] Evitar duplicar a mesma lógica entre endpoints de tools e workflows;
     ambos devem chamar os mesmos adaptadores registrados.
3. **Evoluir o contrato e runtime de workflows**
   - [x] Decidir que processors e transforms determinísticos são expostos como
     tools tipadas, enquanto extração estruturada é um nó `agent` com contrato
     de saída; não criar tipos de nó duplicados nesta etapa.
   - [x] Validar schemas JSON de entrada/saída e referências estáticas entre nós
     antes de chamar cada etapa.
   - [x] Preservar schemas carregados ao salvar workflows pelo frontend, mesmo
     sem uma interface para editá-los.
   - [ ] Evoluir além do caminho linear somente quando branching, condições ou
     revisão humana forem suportados ponta a ponta pelo runtime.
4. **Migrar manutenção sem quebrar consumidores**
   - [x] Expressar o fluxo como a definição versionada
     `maintenance-service-extractor`, persistida no `WorkflowDefinitionStore` e
     executada pelo runtime geral.
   - [x] Reutilizar `artifacts.to_text` e os adapters registrados para texto,
     transcrição de áudio e leitura de texto em imagens; manter extração e
     grounding como etapas do domínio.
   - [x] Preservar `POST /v1/maintenance/extractions` como fachada compatível,
     com contrato de resposta `1.0`.
   - [x] Preservar evidências, ausência de inferências, erros explícitos,
     vínculo de artifacts, traces, timeout e limite de resposta.
5. **Verificar reutilização e operação**
   - [ ] Demonstrar um segundo workflow de domínio, ainda que pequeno, usando
     os mesmos processadores e runtime sem importar modelos de manutenção.
   - [ ] Avaliar separadamente os processadores reutilizáveis e cada workflow
     de domínio com datasets, schemas e métricas adequados.
   - [ ] Atualizar o builder para selecionar/configurar essas capacidades e
     inspecionar os artifacts intermediários e sua proveniência.

**Concluído quando:** o fluxo de manutenção for executado pelo runtime geral;
um segundo domínio conseguir reutilizar os processadores sem depender do
contrato ou código de manutenção; e os consumidores existentes continuarem
recebendo o contrato versionado esperado.

Os contratos iniciais estão em `backend/app/models/processing.py`. Eles definem
referências de artifacts e entradas sem transportar bytes ou caminhos locais;
resultados discriminados para transcrição, OCR e análise visual; e localizações
de evidência por timestamp, página, coordenadas normalizadas ou offsets textuais.
Os modelos validam a estrutura e a consistência desses metadados, não os bytes,
formatos ou limites de upload, que continuam sob responsabilidade da API e do
artifact store. A etapa 2 conecta esses contratos aos adapters de processors;
a etapa 3 os complementa com validação de contratos JSON Schema no runtime de
workflows.

A etapa 2 usa esses contratos nos adapters em
`backend/app/processors/`: `artifacts.py` resolve modalidade e constrói a
referência tipada; `audio.py` adapta a tool de transcrição para a saída tipada,
mantendo o formato legado da API; `vision.py` isola a invocação do modelo
multimodal; e `registry.py` registra e executa processors por nome. A seleção
de modalidade e os prompts de manutenção não fazem parte dos adapters. A
implementação de um engine OCR dedicado continua em aberto, pois o repositório
ainda não possui um provider OCR.

A etapa 3 mantém o conjunto de nós do runtime em `agent` e `tool`: tools podem
declarar schemas JSON de entrada e saída, e nós podem sobrescrever esses
contratos; nós `agent` podem declarar schema de saída para extração estruturada.
O workflow também pode declarar schema de entrada. O runtime valida schemas
antes de executar a etapa correspondente e rejeita referências a nós futuros,
inexistentes ou duplicados antes da primeira etapa. Referências atualmente são
IDs inteiros de nós ou `input`, sem seleção de propriedades; `$ref` externo não
é permitido. O fluxo continua linear. O frontend preserva os schemas ao carregar
e salvar definições, mas ainda não oferece edição visual desses contratos.

A etapa 4 moveu a execução para a definição versionada
`maintenance-service-extractor`, com nós `tool` → `agent` → `tool`. O tool
reutilizável `artifacts.to_text` entrega texto direto ou de artifact, usando
transcrição registrada para áudio e o processor de visão para transcrever texto
legível em imagens. O agent aplica o schema P0 e o tool final valida o contrato
e ancora evidências, custos, data e veículo no texto processado. A fachada HTTP
mantém o formato `1.0`, run ID, trace ID, limites síncronos e códigos de erro;
internamente, o run passa a ser persistido como workflow com versão e execuções
por nó. Texto direto continua sendo persistido no input do run somente como
hash; quando object storage está habilitado, os artifacts intermediários do
workflow também são persistidos e ligados ao run.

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

- [x] Expor uma operação de extração que invoque o workflow e valide sua resposta com o contrato P0.
- [x] Expor o resultado estruturado por uma API de domínio, com contrato versionado e adequado para consumo por sistemas externos de histórico de veículos.
- [x] Associar artifacts de entrada/saída, status, erros e traces ao run.
- [x] Definir timeout e tamanho máximo de resposta para execução síncrona.
- [x] Documentar autenticação e formato de requisição/resposta para clientes externos; retornar identificador do run e resultado validado, com erros explícitos.
- [x] Evitar duplicar no backend a lógica de negócio que pertence ao grafo.

**Concluído quando:** um cliente interno ou externo consegue solicitar uma extração pela API e recebe o resultado validado — incluindo serviços, custos, data e veículo quando disponíveis — ou um erro explícito, com histórico rastreável. O sistema externo pode então persistir e apresentar esses dados como histórico do veículo.

### P4 — Interface (app)

- [ ] Suportar entrada textual, upload de áudio e upload de imagem.
- [ ] Mostrar estado de processamento, resultado estruturado, evidências e alertas de revisão.
- [ ] Permitir correção humana antes de exportar ou persistir o resultado final.
- [ ] Preservar a entrada original associada ao resultado.

**Concluído quando:** um usuário consegue enviar cada modalidade e revisar/corrigir a saída sem inspecionar logs.

## API de extração (P3)

`POST /v1/maintenance/extractions` executa o workflow de manutenção. A versão do
contrato retornado é `1.0`; mudanças incompatíveis devem usar uma nova versão
da API/contrato.

Envie exatamente uma das entradas abaixo:

```json
{"text": "Trocar o filtro. Custo total de R$ 650."}
```

```json
{"artifact_id": "UUID-do-artifact", "language": "pt"}
```

`artifact_id` aponta para um artifact previamente persistido pela API. `language`
é opcional e usado na transcrição de áudio. O texto direto aceita até 1 MiB;
uploads mantêm o limite de 25 MiB existente.

Uma resposta concluída contém `run_id`, `trace_id`, `status`, referências
opcionais aos artifacts de entrada/saída e `result` validado pelo contrato P0.
Se o object storage estiver configurado, o artifact de entrada é ligado ao run
e o resultado também é salvo como artifact; sem object storage, o resultado
estruturado ainda é persistido no registro do run quando Postgres está
configurado. A falha retorna HTTP não-2xx com `detail.code`, `detail.message`,
`detail.run_id` e `detail.trace_id`; os erros do run são persistidos.

Exemplo de resposta:

```json
{
  "contract_version": "1.0",
  "run_id": "UUID",
  "trace_id": "UUID",
  "status": "completed",
  "input_artifact_id": null,
  "output_artifact_id": null,
  "result": {
    "services": [
      {"description": "Trocar o filtro", "evidence": "Trocar o filtro."}
    ],
    "needs_review": false,
    "review_reasons": []
  }
}
```

Erros de validação da requisição usam HTTP 422. Artifact inexistente retorna
404; saída inválida do modelo, 502; serviço/modelo indisponível, 503; e timeout,
504. Exemplo de erro de execução:

```json
{
  "detail": {
    "code": "invalid_model_output",
    "message": "Maintenance model output is not valid JSON matching the extraction contract.",
    "run_id": "UUID",
    "trace_id": "UUID"
  }
}
```

O limite síncrono padrão é 120 segundos por execução, configurável por
`MAINTENANCE_EXTRACTION_TIMEOUT_SECONDS`. As chamadas ao modelo têm timeout
padrão de 90 segundos (`MAINTENANCE_MODEL_TIMEOUT_SECONDS`), a resposta/model
output é limitada a 1 MiB e até quatro extrações podem executar ao mesmo tempo.
Execuções que excedem o limite HTTP retornam 504 e ficam registradas como
falhas; a chamada de modelo/transcrição já iniciada pode terminar em background.
Imagens requerem um modelo Ollama multimodal configurado em
`MAINTENANCE_VISION_MODEL`; o modelo textual usa `MAINTENANCE_MODEL` (padrão
`qwen3:14b`).

**Autenticação:** a API atual não implementa autenticação. O endpoint deve ficar
restrito a uma rede confiável e não deve ser exposto publicamente; antes de uso
externo em produção, deve ser protegido por autenticação/autorização no gateway
ou na aplicação.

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
- `maintenance-service-extractor` em `backend/app/workflows/maintenance.py` é a definição versionada executada pelo `WorkflowRuntime`; ela prepara a entrada, extrai com o contrato P0 e valida a saída.
- `artifacts.to_text` em `backend/app/processors/tools.py` resolve artifacts por ID, chama os adapters registrados de áudio/visão e preserva a referência e o resultado tipado do processor.
- Evidências textuais, valores, data e dados do veículo são verificados contra o texto direto, a transcrição ou o texto lido da imagem; ambiguidades devem ser sinalizadas para revisão.
- `ArtifactStore` persiste uploads em object storage e metadados no Postgres; o runtime lê por ID e, quando configurado, persiste e vincula artifacts intermediários e de saída ao run.
- `POST /v1/workflows/run` executa workflows lineares e recebe input JSON; o app atual oferece upload de áudio, mas não imagem.
- A API de manutenção continua sendo a fachada de domínio; seu fluxo interno agora é executado pelo runtime geral, sem mover regras de extração para a UI.
