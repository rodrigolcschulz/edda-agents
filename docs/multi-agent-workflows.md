# Workflows multiagente

## 1. Objetivo

Permitir que o usuario monte um fluxo de agentes especializados que colaboram para resolver um problema maior. Cada etapa do fluxo recebe uma entrada, executa um agente ou uma tool e entrega um artefato para a proxima etapa.

Exemplo de fluxo:

```mermaid
flowchart LR
    A[Audio do problema] --> B[Transcricao]
    B --> C[Gerente de Projetos]
    C --> D[Agente Desenvolvedor]
    D --> E[Agente de Testes]
    E --> F[Resultado do workflow]
```

O objetivo nao e transformar todos os casos em uma cadeia fixa. O builder deve permitir fluxos lineares, ramificacoes, validacoes, repeticoes e pontos de aprovacao humana.

## 2. O que ja existe no repositorio

A base atual ja possui componentes importantes:

- `AgentDefinition` representa a configuracao de um agente.
- `GraphBuilder` transforma uma definicao em um grafo LangGraph.
- `AgentRuntime` executa o ciclo `memory -> plan -> act -> reflect`.
- `ToolRegistry` registra e executa tools locais ou sandboxed.
- `DockerToolSandbox` isola tools em containers sem rede e com limites de recursos.
- O checkpointer do LangGraph preserva o estado de uma thread.
- O frontend possui um canvas inicial com nos de prompt, tool, retrieval e guardrail.

Esses componentes permitem executar um agente com tools. Eles ainda nao representam um workflow no qual varios agentes independentes trocam artefatos entre si.

## 3. O que ainda nao existe

Hoje o sistema tem as seguintes limitacoes para esse caso:

1. Uma chamada de `AgentRuntime.run` recebe um agente e uma mensagem, nao um workflow.
2. O `GraphBuilder` constroi os nos internos de um unico agente.
3. Os nos atuais do frontend sao toggles de capacidades; ainda nao sao nos posicionaveis ligados por arestas.
4. Existe um schema de workflow em memoria, mas ainda nao existe persistencia de workflows e versoes.
5. Existe um contrato basico de artefato entre etapas, mas ainda falta validacao por schema de entrada e saida.
6. Nao existe uma tool de ingestao de audio ou transcricao.
7. Existe uma API sincrona para iniciar uma execucao curta, mas ainda nao existe acompanhamento de execucoes longas.
8. Cada etapa registra seu run e trace, mas ainda falta um trace pai persistido e um estado de workflow resumivel.

Portanto, essa capacidade ja possui uma primeira implementacao no runtime. O proximo salto e evoluir o executor em memoria para um componente de workflows persistido e visual, nao apenas cadastrar mais agentes.

## 4. Exemplo detalhado

### 4.1 Entrada

O usuario envia um arquivo de audio contendo uma descricao de problema. A entrada deve conter pelo menos:

- identificador do arquivo ou objeto armazenado;
- tipo e tamanho do arquivo;
- idioma, quando conhecido;
- identificador do usuario e da execucao;
- metadados de privacidade e retencao.

O audio nao deve ser enviado diretamente para um prompt sem controle de tamanho, formato e acesso. A etapa de ingestao deve validar o arquivo e disponibilizar uma referencia segura para a tool de transcricao.

### 4.2 No de transcricao

Responsabilidade:

- receber a referencia do audio;
- chamar uma tool ou um servico de speech-to-text;
- produzir uma transcricao textual;
- informar idioma, confianca e eventuais erros;
- preservar a referencia do audio sem duplicar dados desnecessariamente.

Possiveis implementacoes:

- uma tool sandboxed que executa Whisper localmente;
- um adaptador para um servico externo de transcricao;
- um modelo local executado por container dedicado.

A saida deve ser um artefato estruturado, por exemplo:

```json
{
  "type": "transcript",
  "text": "Precisamos corrigir o fluxo de cadastro...",
  "language": "pt-BR",
  "confidence": 0.94,
  "source": "audio://upload/123"
}
```

### 4.3 No do gerente de projetos

Responsabilidade:

- receber a transcricao;
- interpretar o problema;
- criar cards de User Story;
- classificar prioridade, tipo e complexidade;
- registrar riscos, duvidas e dependencias;
- produzir um backlog estruturado para o proximo agente.

Esse no pode usar o agente salvo em `agents/gerente_projetos.md`. O conteudo do arquivo deve ser cadastrado como `system_prompt` de uma definicao de agente.

Saida recomendada:

```json
{
  "type": "project-plan",
  "summary": "...",
  "cards": [],
  "risks": [],
  "questions": [],
  "assumptions": []
}
```

### 4.4 No do agente desenvolvedor

Responsabilidade:

- receber o plano do gerente;
- consultar o repositorio ou contexto autorizado;
- propor ou implementar alteracoes;
- produzir um patch, arquivos alterados ou uma especificacao tecnica;
- informar dependencias e bloqueios.

Por seguranca, o agente desenvolvedor nao deve receber acesso irrestrito ao host. Operacoes de leitura, escrita, comandos e acesso a rede devem ser expostas por tools com allowlist, sandbox e aprovacao quando necessario.

### 4.5 No do agente de testes

Responsabilidade:

- receber o resultado do desenvolvedor;
- executar testes permitidos;
- analisar falhas;
- produzir relatorio de validacao;
- decidir se o workflow termina, volta para o desenvolvedor ou solicita intervencao humana.

A saida pode ser:

```json
{
  "type": "test-report",
  "status": "passed",
  "tests_run": 12,
  "failures": [],
  "recommendation": "ready_for_review"
}
```

## 5. Modelo conceitual

O componente de workflows representa grafos declarativos. Um grafo pode ser linear, ramificado ou conter ciclos controlados. Os agentes sao nos reutilizaveis do grafo; o workflow define como eles colaboram e o runtime executa o grafo.

Um workflow deve ser uma definicao declarativa composta por nos e arestas:

```text
WorkflowDefinition
- id
- name
- version
- input_schema
- nodes
- edges
- entry_node
- output_node
- policies

WorkflowNode
- id
- kind: agent | tool | transform | condition | approval
- agent_id, quando kind=agent
- tool_name, quando kind=tool
- config
- input_mapping
- output_schema
- retry_policy
- timeout_seconds

WorkflowEdge
- source_node_id
- target_node_id
- condition, quando houver roteamento
```

O estado de execucao deve ser separado da definicao:

```text
WorkflowRun
- id
- workflow_id
- status
- input
- current_node
- context
- artifacts
- error
- started_at
- finished_at

NodeRun
- workflow_run_id
- node_id
- agent_run_id ou tool_run_id
- status
- input_artifact_ids
- output_artifact_ids
- trace_id
```

## 6. Agente, tool e transform

Esses tipos devem ter responsabilidades diferentes:

- **Agente**: interpreta contexto e produz uma decisao ou artefato usando um prompt e um modelo.
- **Tool**: executa uma capacidade deterministica ou uma integracao externa, como transcricao, busca, testes ou armazenamento.
- **Transform**: converte dados entre contratos sem chamar um modelo, por exemplo extrair texto, validar JSON ou normalizar campos.
- **Condition**: escolhe uma proxima aresta com base no estado.
- **Approval**: pausa a execucao ate uma aprovacao humana.

A transcricao pode ser uma tool, enquanto gerente, desenvolvedor e testes podem ser agentes. Uma validacao do schema entre eles deve ser um transform ou guardrail, e nao necessariamente outro agente.

## 7. Arquitetura de execucao recomendada

A primeira implementacao pode usar um grafo LangGraph por workflow:

```mermaid
flowchart TD
    I[Workflow input] --> R[Resolve workflow]
    R --> N1[Transcription tool]
    N1 --> V1[Validate transcript]
    V1 --> N2[Project manager agent]
    N2 --> V2[Validate project plan]
    V2 --> N3[Developer agent]
    N3 --> N4[Test agent]
    N4 --> C{Tests passed?}
    C -->|No, retry| N3
    C -->|Yes| O[Workflow output]
```

O runtime deve:

1. carregar uma versao imutavel do workflow;
2. validar a entrada;
3. resolver agentes e tools pelos IDs registrados;
4. executar cada no com contexto limitado ao necessario;
5. salvar artefatos intermediarios;
6. aplicar timeout, retry e limite de custo;
7. registrar um trace pai e traces filhos;
8. permitir resume pelo checkpointer;
9. encerrar, repetir ou pausar conforme as condicoes do grafo.

## 8. Persistencia e migration

A funcionalidade exigira novas entidades persistidas quando sair do prototipo. Uma evolucao provavel inclui:

- `workflows`;
- `workflow_versions`;
- `workflow_nodes`;
- `workflow_edges`;
- `workflow_runs`;
- `workflow_node_runs`;
- `artifacts`;
- `artifact_links`.

Nesse ponto, uma ferramenta de migrations como Alembic passa a ser adequada. Nao e necessario criar essas tabelas para apenas documentar o caso ou continuar executando agentes individuais. A migration deve entrar junto com a primeira implementacao persistida de workflows.

## 9. Evolucao do frontend

O frontend apresenta workflows como composicoes genericas de agentes e tools registradas. A entrada e um objeto JSON, e o contrato de entrada pode ser definido como JSON Schema opcional. Contratos de dominio pertencem a definicao e a execucao do workflow no backend; nao exigem uma tela ou categoria de produto especifica.

O workflow de extracao de manutencao automotiva e um exemplo gerenciado pela plataforma, listado e executavel pelo builder generico. Sua definicao, agente extrator e tools de preparacao/validacao permanecem protegidos contra edicao direta; o contrato de dominio continua especifico do workflow.

O builder atual pode evoluir em etapas:

1. substituir os toggles de capacidades por um canvas real de nos e arestas;
2. permitir adicionar agentes salvos, tools e transforms;
3. configurar entrada e saida de cada no;
4. validar conexoes e schemas antes de salvar;
5. salvar workflow e versao no backend;
6. executar em modo sandbox;
7. mostrar o estado atual, artefatos e trace por etapa;
8. permitir retry de um no e retomada a partir de checkpoint.

A tela de agentes continuaria sendo responsavel pelo cadastro dos agentes. Uma tela de workflows seria responsavel por combinar esses agentes.

## 10. Roadmap sugerido

O roadmap atual cobre agente individual, tools, LangGraph, memoria, builder visual inicial, observabilidade e avaliacao. Ele ainda nao explicita workflows multiagente. O caso deve entrar como uma nova frente, depois da fundacao do builder e da persistencia real:

### Fase W1 - Contratos e runtime

- [x] Criar `WorkflowDefinition`, `WorkflowNode` e `WorkflowEdge`.
- [~] Criar contratos de artefatos e validacao entre etapas. O contrato basico existe; validacao por schema ainda falta.
- [x] Executar um workflow linear em memoria.
- [x] Reutilizar agentes salvos como nos de workflow.
- [~] Adicionar trace pai, trace por no e estado resumivel. O trace pai, traces por no e metricas agregadas ja persistem no banco; resume por checkpoint ainda falta.

### Fase W2 - Tools e transforms

- [ ] Criar interface de tool de transcricao.
- [ ] Implementar adaptador local para Whisper ou outro transformer escolhido.
- [ ] Criar transforms de validacao e normalizacao.
- [ ] Adicionar retry, timeout e limite de custo por no.

### Fase W3 - Builder de workflows

- [~] Canvas inicial de workflow linear com selecao, adicao, remocao e reordenacao de agentes.
- [x] Seletor de agentes salvos e tools registradas.
- [ ] Mapeamento de entrada e saida entre nos.
- [ ] Validacao visual de fluxo invalido.
- [ ] Sandbox para executar um workflow completo.

### Fase W4 - Persistencia e operacao

- [ ] Persistir workflows e versoes.
- [~] Persistir artefatos e historico de execucao. O historico do workflow e dos nos ja e persistido; artefatos ainda permanecem no payload da execucao.
- [ ] Adicionar migrations versionadas.
- [ ] Executar workflows longos de forma assincrona com fila.
- [ ] Adicionar aprovacao humana e retomada.

### Fase W5 - Exemplo demonstravel

- [ ] Audio de entrada.
- [ ] Transcricao.
- [ ] Gerente de projetos.
- [ ] Agente desenvolvedor com acesso controlado ao repositorio.
- [ ] Agente de testes.
- [ ] Relatorio final com artefatos, status e traces.

## 11. Riscos e decisoes

### Riscos

- Audio pode conter dados pessoais ou informacoes confidenciais.
- Agentes podem produzir formatos incompatíveis sem schemas intermediarios.
- Acesso do agente desenvolvedor ao repositorio pode causar alteracoes destrutivas.
- Workflows longos podem exceder timeout de uma requisicao HTTP.
- Loops entre desenvolvedor e testes podem consumir custo sem convergir.
- Reexecutar uma etapa pode duplicar efeitos externos se as tools nao forem idempotentes.

### Decisoes recomendadas

1. Usar artefatos tipados entre nos, em vez de passar apenas texto livre.
2. Persistir cada versao de workflow para permitir reproducibilidade.
3. Manter o agente generico e compor especializacoes no workflow.
4. Tratar tools, transforms e agentes como tipos diferentes de no.
5. Executar o primeiro prototipo linear de forma sincrona e evoluir para fila quando houver audio, codigo ou execucoes demoradas.
6. Exigir sandbox e allowlist para tools de arquivos, shell, rede e repositorio.

## 12. Conclusao

Sim, e possivel criar esse fluxo neste repositorio. A arquitetura atual ja fornece LangGraph, definicoes de agentes, tools sandboxed, checkpointer e tracing, que sao os blocos fundamentais. O que falta e uma camada de workflow multiagente: schema de composicao, contratos de artefatos, executor de workflow, persistencia e uma interface visual de nos e arestas.

O caso de audio -> transcricao -> gerente -> desenvolvedor -> testes e um bom primeiro workflow demonstravel porque exercita tools, agentes especializados, transformacoes, condicoes, retries, seguranca, observabilidade e avaliacao em um unico exemplo.
