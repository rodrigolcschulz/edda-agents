# Roadmap: workflow de extração de manutenção automotiva

## Objetivo

Receber relatos em texto, áudio, imagem ou PDF e retornar os serviços de
manutenção identificados em um formato estruturado, com evidências da fonte e
sem inventar dados ausentes. Neste caso de uso, o usuário submete o documento
para registrar a manutenção; a confirmação humana define se os itens extraídos
serão gravados como serviços realizados. O agente extrai os dados, não decide
se o serviço aconteceu. O primeiro caso de referência está em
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
| App/cliente | Enviar texto ou artifacts, apresentar os itens extraídos, coletar a confirmação do usuário de que foram realizados e permitir correções antes de gravar o histórico. |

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
   validação, confirmação humana e saída. Manutenção automotiva é uma definição
   versionada desse tipo. A confirmação é uma decisão do usuário, não uma
   inferência do modelo.

Não se deve forçar todas as modalidades a virar texto simples quando isso
descarta informação útil. Também não se deve criar um schema universal de negócio:
reutiliza-se a capacidade de extração estruturada, não o contrato de manutenção.

### Estado atual e acoplamentos a remover

- A API de artifacts aceita texto, Markdown, áudio, imagem e PDF, mas somente
  para os tipos e limites documentados neste arquivo; isso não significa suporte
  universal a qualquer mídia ou formato.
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
  são verificadas antes da execução. Ainda não há pausa e retomada de runs para
  coletar confirmação humana; o endpoint de extração atual é síncrono e não
  oferece um estado de espera por resposta.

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
   - [ ] Adicionar uma etapa reutilizável de entrada humana, configurável na
     definição do workflow, que pause o run, persista a pergunta e retome o
     mesmo run com uma resposta validada pelo schema.
   - [ ] Persistir checkpoints e expor operações para consultar runs aguardando
     resposta e retomá-los, sem perder artifacts, traces ou proveniência.
   - [ ] Permitir que o builder configure a pergunta, as opções e o
     encaminhamento de cada resposta; por exemplo, "Estes serviços foram
     realizados?".
   - [ ] Implementar branching/condições apenas conforme necessários para
     encaminhar a resposta humana sem executar etapas indevidas.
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
   - [ ] Extrair PDFs com texto nativo e PDFs digitalizados, preservando a
     referência ao artifact e a página de cada evidência; validar formato,
     tamanho e conteúdo no upload.
   - [ ] Após a extração, pausar o workflow para perguntar se os itens
     apresentados foram realizados. Um "sim" confirma os itens extraídos como
     serviços realizados; um "não" não os grava como manutenção concluída.
   - [ ] Manter a resposta do usuário separada dos fatos extraídos e do output
     do modelo; registrar a decisão e sua proveniência no run.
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
- [x] Aceitar arquivos Markdown UTF-8 como artifacts de texto, limitados a 1 MiB.
- [x] Adicionar ingestão de PDF, com limites e validação de assinatura/conteúdo.
- [x] Persistir o arquivo original e metadados; disponibilizar leitura controlada do artifact por ID.
- [x] Limpar arquivos temporários mesmo em falhas e não aceitar caminhos arbitrários do cliente.
- [x] Manter a transcrição de áudio existente compatível com o novo fluxo.

**Concluído quando:** entradas de texto, Markdown, áudio, imagem e PDF são validadas e persistidas; o backend consegue recuperar conteúdo pelo ID do artifact, sem depender de caminhos do filesystem fornecidos pelo cliente. Markdown aceita até 1 MiB; PDF aceita até 25 MiB e 50 páginas.

### P2 — Workflow de extração (LangGraph)

- [x] Definir um grafo com normalização da entrada, extração, validação e saída estruturada.
- [x] Rota de áudio: chamar a tool de transcrição existente e preservar a referência ao arquivo de origem.
- [x] Rota de imagem: usar um modelo com visão ou OCR conforme o tipo de imagem e as capacidades disponíveis.
- [x] Rota de PDF: extrair texto nativo quando disponível e usar OCR/visão para páginas digitalizadas; preservar números de página e evidências ligados ao artifact original.
- [x] Rota de texto: enviar o texto diretamente à extração.
- [x] Incluir evidência por serviço, valores somente quando explícitos e sinalização de revisão para ambiguidades.
- [x] Tratar erros de modalidade e saídas inválidas explicitamente.
- [ ] Após extrair e validar, pausar o run e perguntar ao usuário se os serviços listados foram realizados; aceitar resposta estruturada e retomar o run.

**Concluído quando:** texto, áudio, imagem e PDF produzem o contrato P0; a confirmação humana é persistida como decisão do usuário, separada dos dados extraídos; e ambiguidades de conteúdo não viram fatos inventados.

### P3 — Integração de execução (backend)

- [x] Expor uma operação de extração que invoque o workflow e valide sua resposta com o contrato P0.
- [x] Expor o resultado estruturado por uma API de domínio, com contrato versionado e adequado para consumo por sistemas externos de histórico de veículos.
- [x] Associar artifacts de entrada/saída, status, erros e traces ao run.
- [x] Definir timeout e tamanho máximo de resposta para execução síncrona.
- [x] Documentar autenticação e formato de requisição/resposta para clientes externos; retornar identificador do run e resultado validado, com erros explícitos.
- [x] Evitar duplicar no backend a lógica de negócio que pertence ao grafo.
- [ ] Expor estado de run aguardando confirmação e operação autenticada para retomar o mesmo run com a resposta do usuário.
- [ ] Atualizar a API versionada para distinguir execução em andamento/aguardando confirmação de execução concluída; só retornar os serviços como realizados após resposta afirmativa, para que o consumidor os persista no histórico.
- [ ] Validar e persistir a lista corrigida pelo usuário junto com a decisão, mantendo a extração original do modelo para proveniência.
- [ ] Tornar a retomada idempotente para que reenvios não dupliquem serviços ou decisões.

**Concluído quando:** um cliente consegue iniciar a extração, receber o resultado para confirmação, retomar o run e obter uma decisão rastreável; após resposta afirmativa, os serviços ficam disponíveis para gravação como realizados. Falhas e timeouts continuam explícitos.

### P4 — Interface (app)

- [x] Suportar entrada textual e upload de Markdown, áudio, imagem e PDF.
- [ ] Mostrar estado de processamento, resultado estruturado, evidências e estado aguardando confirmação.
- [ ] Perguntar se os serviços apresentados foram realizados; um "sim" confirma todos os itens exibidos para registro como manutenção concluída.
- [ ] Permitir corrigir ou remover itens extraídos antes da confirmação; não exigir NF nem valor para registrar os serviços.
- [ ] Preservar a entrada original associada ao resultado.

**Concluído quando:** um usuário consegue enviar texto, áudio, imagem ou PDF, confirmar os serviços realizados e corrigir os dados extraídos sem inspecionar logs.

## API de extração (P3)

`POST /v1/maintenance/extractions` executa o workflow de manutenção de forma
síncrona. A versão do contrato retornado é `1.0`; mudanças incompatíveis devem
usar uma nova versão da API/contrato. A operação atual não pausa para uma
resposta humana; o fluxo alvo requer uma evolução versionada da API para
retornar runs aguardando confirmação e retomá-los depois.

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
`gpt-6-luna`, via `OPENAI_API_KEY`/`OPEN_AI_API_KEY`). Defina um nome de modelo
Ollama, como `qwen3:8b`, para usar Ollama no lugar dele.

**Autenticação:** a API atual não implementa autenticação. O endpoint deve ficar
restrito a uma rede confiável e não deve ser exposto publicamente; antes de uso
externo em produção, deve ser protegido por autenticação/autorização no gateway
ou na aplicação.

### P5 — Avaliação e operação

- [ ] Criar dataset de avaliação anonimizado com texto, transcrições, imagens e PDFs representativos.
- [ ] Medir identificação dos serviços, valores/moeda, data e dados do veículo, evidências por página e alucinações.
- [ ] Adicionar testes de integração sem chamadas reais a modelos pagos, incluindo pausa, retomada, correção humana e idempotência.
- [ ] Avaliar execução assíncrona, retries, autenticação, retenção e isolamento por usuário antes de produção.

**Concluído quando:** mudanças no prompt/modelo podem ser comparadas contra uma baseline e falhas operacionais são observáveis.

### Benchmark inicial de modelos — 2026-12-31

Foi executado o workflow completo (`prepare-source` → `extract-maintenance` →
`validate-maintenance`) sem alterar o prompt, o contrato ou o modelo padrão. As
duas entradas foram texto; o timeout por chamada foi 90 segundos. Este é um
smoke test de duas amostras, não conclui a avaliação P5.

| Modelo | Amostra | Resultado |
|---|---|---|
| `qwen3:8b` | `data/88-mecanica.md` | Falhou na validação após 81,79 s: retornou `evidence_page` para uma entrada de texto, rejeitado pelo validador. |
| `qwen3:8b` | `data/16_12_26_ar.md` | Workflow e verificações dos campos esperados passaram em 24,16 s (1.127 tokens de entrada, 1.752 de saída); revisão manual encontrou erro semântico descrito abaixo. |
| `gpt-5.4-mini` | `data/88-mecanica.md` | Passou as cinco verificações (22 serviços e preços, total R$ 5.589, veículo e ausência de data/placa inventadas) em 7,29 s; 1.560 tokens de entrada e 1.515 de saída. |
| `gpt-5.4-mini` | `data/16_12_26_ar.md` | Passou as sete verificações, inclusive sistema do ar-condicionado, data, placa, total e ausência de preços por serviço, em 2,82 s; 1.097 tokens de entrada e 354 de saída. |
| `gpt-6-luna` | `data/88-mecanica.md` | Passou as cinco verificações em 14,55 s; 1.560 tokens de entrada e 3.104 de saída. |
| `gpt-6-luna` | `data/16_12_26_ar.md` | Passou as sete verificações, incluindo sistema do ar-condicionado, em 5,62 s; 1.097 tokens de entrada e 833 de saída. |

Estimativa de custo para as chamadas medidas, usando preços padrão por milhão
de tokens publicados na [tabela oficial da OpenAI](https://developers.openai.com/api/docs/pricing)
e sem aplicar desconto de tokens em cache. As taxas usadas foram US$ 0,75 /
US$ 4,50 por milhão (entrada/saída) para `gpt-5.4-mini` e US$ 0,10 / US$ 0,50
para `gpt-6-luna`:

| Modelo | `88-mecanica.md` | `16_12_26_ar.md` | Total dos dois testes |
|---|---:|---:|---:|
| `gpt-5.4-mini` | US$ 0,0079875 | US$ 0,00241575 | US$ 0,01040325 |
| `gpt-6-luna` | US$ 0,001708 | US$ 0,0005262 | US$ 0,0022342 |

Para esses dois exemplos, `gpt-6-luna` custou aproximadamente 78,5% menos
(US$ 0,0022342 contra US$ 0,01040325). São estimativas calculadas dos tokens
reportados pelo benchmark; o valor faturado pode ser menor se houve cache de
entrada.

Verificações esperadas: `88-mecanica.md` contém 22 itens, total de R$ 5.589,
HB20 1.6 2017 e não informa data nem placa. A referência
`16_12_26_ar.md` contém três serviços, total de R$ 650, HB20x 2017, placa
QAG72C2 e data 16/12/2026.

Apesar de passar o contrato e os campos verificados na referência, o Qwen
descreveu a carga de gás como serviço do sistema de combustível; o texto fonte
trata do ar-condicionado. Portanto, a amostra não é considerada uma extração
correta. No orçamento, além da falha de contrato, 81,79 s fica muito próximo do
timeout de 90 s.

O HTTP 401 com `expired_secret_key` indica que a credencial está expirada; não
permite concluir se há crédito disponível. O saldo não foi verificado e o
`gpt-4o-mini` continua sem benchmark; o erro acima refere-se à tentativa
anterior. Nesta rodada, `gpt-5.4-mini` e `gpt-6-luna` passaram as verificações
dos dois exemplos sem repetir o erro semântico observado no Qwen. O mini foi
mais rápido e gerou menos tokens; o Luna também classificou corretamente os
serviços e teve custo estimado menor. O padrão do extrator foi alterado para
`gpt-6-luna`; duas amostras não certificam uso geral. O `qwen3:8b` continua sem
aprovação.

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

### Fluxo de integração atualmente disponível

1. Para texto curto, chamar diretamente
   `POST /v1/maintenance/extractions` com `{"text":"..."}`. Para texto que
   precise ser registrado como artifact, usar `POST /v1/artifacts/text` com
   `{"text":"..."}` e enviar o `id` retornado na extração.
2. Para Markdown, áudio, imagem ou PDF, enviar `multipart/form-data` no campo `file` para
   `POST /v1/artifacts`; usar o `id` retornado em
   `POST /v1/maintenance/extractions` como `artifact_id`. Áudio aceita WAV,
   MP3, OGG e Opus; imagem aceita PNG, JPEG e WebP; Markdown aceita UTF-8 de até
   1 MiB; PDF aceita até 25 MiB e 50 páginas. Uploads requerem object storage
   configurado. Páginas digitalizadas em PDF usam o modelo de visão configurado
   em `MAINTENANCE_VISION_MODEL`.
3. Consumir a resposta concluída e validar `contract_version`. Hoje a API
   retorna a extração sem perguntar se os serviços foram realizados; o
   consumidor pode apresentar os itens e coletar essa confirmação, mas ela não
   pausa nem retoma o workflow da plataforma.

### Fluxo alvo: confirmação no workflow

1. Receber o documento original como artifact, incluindo PDF, e extrair os
   serviços, evidências e valores explícitos.
2. Pausar o run e apresentar ao usuário os itens extraídos com a pergunta
   configurada no workflow: "Estes serviços foram realizados?" O usuário deve
   poder corrigir ou remover itens antes de responder.
3. Um "sim" confirma que os itens apresentados foram realizados e permite
   registrá-los como manutenção concluída. Um "não" não cria um registro de
   serviço concluído. Essa resposta é uma declaração do usuário; o agente não
   verifica se o serviço aconteceu.
4. Persistir a decisão humana separada da extração, ligada ao run, ao usuário
   e ao artifact original. Nota fiscal e valor são opcionais: ausência de valor
   não impede o registro dos serviços.

O fluxo exige suporte da plataforma para pausar e retomar um workflow, uma API
para consultar/retomar o run e uma UI para coletar a resposta. A extração
continua sendo um resultado distinto da decisão de registrar os itens como
realizados.

Em ambas as rotas de extração, o request deve conter exatamente um entre
`text` e `artifact_id`. `language` é opcional e serve de indicação para
transcrição de áudio. O endpoint é síncrono; uma conclusão retorna HTTP 200.
Uma falha retorna HTTP não-2xx e, para erros de execução, `detail` contém
`code`, `message`, `run_id` e `trace_id`. `input_artifact_id` e
`output_artifact_id` na resposta podem ser `null`; a persistência de artifacts
de saída depende de object storage.

### Semântica do resultado para o consumidor

O `result` de `contract_version: "1.0"` contém:

| Campo | Tipo/semântica |
| --- | --- |
| `maintenance_date` | Data ISO `YYYY-MM-DD` ou `null`; somente quando sustentada pela fonte. |
| `vehicle` | Objeto ou `null`. `model` e `license_plate` são strings ou `null`; `year` é inteiro ou `null`. São apenas os identificadores extraídos, não um ID canônico de veículo. |
| `services` | Lista que pode estar vazia. Cada serviço exige `description` e `evidence`; `evidence_page` é inteiro ou `null` e aponta para a página do PDF; `action` e `system` são strings ou `null`; `parts_or_materials` é uma lista de strings; `amount` é uma string decimal JSON ou `null`; `confidence` é número de 0 a 1 ou `null`. |
| `total_amount` | String decimal JSON ou `null`; representa apenas um total explicitamente informado, não a soma/inferência dos serviços. |
| `currency` | String ou `null`; o schema exige três letras maiúsculas. Só deve ser tratada como informada quando sustentada pela fonte; o formato não valida se o código corresponde a uma moeda existente. |
| `needs_review` | Booleano que indica incerteza na extração que requer revisão; não representa se o serviço foi realizado. |
| `review_reasons` | Lista de motivos de revisão; pode estar vazia. |

Campos anuláveis podem vir como `null`; coleções ausentes são retornadas como
listas vazias. Valores monetários usam `Decimal` no backend e são serializados
como strings decimais JSON, por exemplo `"650.00"`, não como números JSON.
`evidence` é texto literal da fonte processada para cada serviço. Em PDFs,
`evidence_page` identifica a página em que a citação foi encontrada. A resposta
ainda não contém a decisão humana sobre registrar os serviços como realizados.
`confidence` não é garantia de correção. A extração não cria ID do veículo,
odômetro, oficina, usuário, registro de manutenção, decisão humana ou
deduplicação. Não converter valores ausentes em zero. No fluxo alvo, a decisão
de registrar os itens como realizados será coletada e persistida separadamente
do resultado de extração.

O app deve persistir seus próprios identificadores e vínculo entre a resposta,
`run_id`/`trace_id`, artifact original quando houver, veículo e usuário.
Requisições síncronas não oferecem chave de idempotência, endpoint público para
consultar/repetir um run, callback assíncrono ou retries gerenciados. O app
precisa definir como lidar com timeout/reenvio e evitar duplicar registros. A
API atual não implementa autenticação nem isolamento por usuário; não a exponha
diretamente à internet ou a clientes finais. Antes de operação multiusuário ou
produção, adicionar autenticação/autorização, isolamento, política de retenção
e proteção operacional no gateway ou na aplicação.

## Estado atual relevante

- `POST /v1/artifacts` recebe Markdown UTF-8 de até 1 MiB, áudio (WAV, MP3, OGG, Opus), imagem (PNG, JPEG, WebP) ou PDF de até 25 MiB/50 páginas; valida extensão, MIME type e assinatura, e retorna o ID do artifact persistido.
- `POST /v1/artifacts/text` persiste texto UTF-8 de até 1 MiB e retorna o ID do artifact.
- `POST /v1/tools/transcribe` mantém a transcrição de áudio e a resposta existente, além de continuar associando o artifact de origem quando o object storage está configurado.
- `maintenance-service-extractor` em `backend/app/workflows/maintenance.py` é a definição versionada executada pelo `WorkflowRuntime`; ela prepara a entrada, extrai com o contrato P0 e valida a saída.
- `artifacts.to_text` em `backend/app/processors/tools.py` resolve artifacts por ID, chama os adapters registrados de áudio/visão/PDF e preserva a referência e o resultado tipado do processor.
- PDFs usam texto nativo por página quando disponível e o modelo de visão para páginas sem texto; cada serviço extraído inclui `evidence_page`, derivado da página que contém sua evidência literal.
- Evidências textuais, valores, data e dados do veículo são verificados contra o texto direto, a transcrição ou o texto lido da imagem/PDF; ambiguidades devem ser sinalizadas para revisão.
- `ArtifactStore` persiste uploads em object storage e metadados no Postgres; o runtime lê por ID e, quando configurado, persiste e vincula artifacts intermediários e de saída ao run.
- `POST /v1/workflows/run` executa workflows lineares e recebe input JSON; o runtime não pausa para input humano. O app atual oferece upload de Markdown, áudio, imagem e PDF, mas ainda não implementa confirmação humana persistida.
- A API de manutenção continua sendo a fachada de domínio; seu fluxo interno agora é executado pelo runtime geral, sem mover regras de extração para a UI.
