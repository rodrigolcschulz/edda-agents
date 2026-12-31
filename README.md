# Edda Agents — Plataforma de Criação de Agentes de IA

> Plataforma self-service onde usuários criam, testam e publicam agentes de IA (LLM + tools + RAG + memória) através de um builder visual, com observabilidade e governança de nível de produção.

Projeto de portfólio focado em demonstrar competência de **AI Engineering** (não só "chamar uma API de LLM"): orquestração de agentes, RAG, memória, roteamento de modelos, observabilidade/tracing, avaliação e segurança multi-tenant.

https://github.com/user-attachments/assets/a0ba836a-f128-4905-b1c2-f3774ab14180

---

## 1. Visão do produto

Um usuário entra na plataforma, monta um agente num canvas visual (system prompt, tools disponíveis, fontes de RAG, modelo/roteamento, regras de guardrail), testa numa sandbox de chat, e publica. O agente publicado vira um endpoint (API/chat widget) que qualquer app pode consumir.

**Analogia de mercado:** o que Dify/Flowise/Langflow fazem — mas construído do zero, para mostrar domínio da engine por baixo do builder, não só a configuração de uma ferramenta pronta.

### Princípio de produto: plataforma agnóstica, workflows de domínio

A plataforma deve oferecer capacidades reutilizáveis — ingestão e armazenamento de
artifacts, processamento por modalidade, agentes, tools, validação, observabilidade
e execução de workflows. Casos como manutenção automotiva devem ser workflows de
domínio compostos por essas capacidades, com seus próprios prompts, schemas,
regras de validação e avaliações; não devem definir o núcleo da plataforma.

“Agnóstico” não significa um schema universal para qualquer negócio. Significa
que clientes podem combinar capacidades comuns e fornecer contratos de entrada e
saída adequados ao seu domínio. Áudio, imagem e texto podem exigir processadores
diferentes; todos devem preservar a referência ao artifact original e a
proveniência das evidências.

**Estado atual:** a normalização de artifacts e os adapters de transcrição e
visão já são capacidades separadas; os prompts e o schema de extração continuam
específicos do workflow de manutenção. O executor geral suporta fluxos lineares
com nós `agent` e `tool`, valida schemas JSON de entrada/saída e referências a
etapas anteriores. A manutenção já é uma definição versionada executada por
esse runtime, usando `artifacts.to_text`, um agent de domínio e validação P0; a
API de manutenção continua compatível. O runtime ainda não oferece branching,
conditions, revisão humana ou edição visual de schemas. O
[roadmap do workflow de manutenção](docs/maintenance-service-extractor-roadmap.md)
registra a migração e os próximos passos.

---

## 2. Arquitetura

```
┌─────────────────────────────────────────────────────────────────┐
│                        FRONTEND (React)                         │
│  ┌───────────────┐  ┌──────────────┐  ┌───────────────────────┐ │
│  │ Agent Builder │  │ Chat Sandbox │  │ Dashboard/Traces      │ │
│  │ (canvas nós)  │  │  (teste)     │  │ (UI local + Langfuse) │ │
│  └───────────────┘  └──────────────┘  └────────────────────┘    │
└───────────────────────────┬─────────────────────────────────────┘
                             │ REST / WebSocket (streaming)
┌───────────────────────────▼────────────────────────────────────┐
│                    BACKEND API (FastAPI)                       │
│  - Auth (JWT/OAuth) + multi-tenancy (RLS)                      │
│  - CRUD de definições de agente (versionado)                   │
│  - Publica definição → LangGraph runtime                       │
└───────────────────────────┬────────────────────────────────────┘
                             │
┌───────────────────────────▼─────────────────────────────────────┐
│                 AGENT RUNTIME (LangGraph)                       │
│  - Interpreta a definição declarativa do agente                 │
│  - Nó: router de modelo (custo/latência/capacidade)             │
│  - Nó: plan → act → reflect (loop com condição de saída)        │
│  - Nó: rules/guardrails (pré e pós execução)                    │
│  - Nó: tool calling (sandboxed)                                 │
│  - Checkpointer Postgres = memória de curto prazo (thread)      │
│  - Store Postgres = memória de longo prazo (cross-thread)       │
└───────┬───────────────────────────────────┬─────────────────────┘
        │                                   │
┌───────▼───────────────┐          ┌───────────▼────────────────────┐
│  Postgres + pgvector  │          │        Langfuse (self-host)    │
│  - agents (config)    │          │  - tracing de cada execução    │
│  - documents/chunks   │          │  - custo/latência por passo    │
│  - checkpoints        │          │  - avaliação/scores            │
│  - long-term memory   │          └────────────────────────────────┘
└───────────────────────┘
```

---

## 3. Stack (100% open-source)

| Camada | Ferramenta | Papel |
|---|---|---|
| Orquestração de agente | **LangGraph** | grafo de estado, loops plan-reflect, checkpointing, roteamento condicional |
| Integrações LLM | **LangChain** | wrappers de provedores, retrievers, loaders |
| API backend | **FastAPI** | CRUD, auth, streaming (SSE/WebSocket) |
| Banco | **PostgreSQL + pgvector** | dados relacionais, checkpoints, embeddings/RAG |
| Observabilidade/tracing | **Frontend local trace + Langfuse** (self-host, MIT) | UI mostra cada passo do runtime; Langfuse registra execução, custo e avaliação |
| Frontend | **React + React Flow** | canvas de construção do agente (nós e arestas) |
| Transcrição de áudio | **faster-whisper** (extra opcional `speech`) | tool local para WAV, MP3, OGG e Opus, incluindo áudios do WhatsApp |
| Fila (opcional, fase 2) | **Redis / RQ** | execução assíncrona de agentes de longa duração |
| Sandbox de execução de tools | **Docker / gVisor / Firecracker** | isolar execução de código/tools de terceiros |

> **Nota sobre LangSmith:** ele NÃO é open-source (plataforma fechada, self-host só em plano Enterprise). Por isso o tracing fica com Langfuse, que é MIT e self-hostável em todos os planos.

> **Política de custos:** o runtime local pode usar Ollama; o workflow de extração de manutenção usa `gpt-6-luna` via API OpenAI por padrão e requer `OPENAI_API_KEY` (ou `OPEN_AI_API_KEY`) no ambiente do backend. O custo estimado está registrado no roadmap. Para executar essa extração com Ollama, configure `MAINTENANCE_MODEL` com um nome de modelo local. A observabilidade usa Langfuse self-hosted, sem dependência do Langfuse Cloud.

---

## 4. Modelo de dados (núcleo)

- `agents` — definição declarativa (JSON): nome, system prompt, modelo(s), tools habilitadas, fontes de RAG, regras/guardrails, versão.
- `agent_versions` — histórico versionado (nunca sobrescreve, cria nova versão).
- `documents` / `chunks` — RAG: texto + embedding (pgvector) + metadata + `tenant_id`.
- `threads` — conversas (mapeiam para `thread_id` do checkpointer do LangGraph).
- `long_term_memory` — fatos extraídos por usuário/agente, com embedding para busca semântica.
- `runs` — cada execução do agente (status, custo, duração, trace_id do Langfuse).
- `runs` com `kind = workflow` — histórico agregado de uma execução de workflow, incluindo versão, status, tokens, custo e trace pai.
- `workflow_node_runs` — execução de cada nó do workflow, vinculada ao run do agente, artefatos e trace da etapa.
- `workflow_definitions` — definições JSON versionadas de workflows, com nome, nós, arestas e data de atualização.

Todas as tabelas com `tenant_id` + Row Level Security (RLS) no Postgres.

---

## 5. Roadmap (por fases)

### Fase 0 — Fundação
- [x] Setup inicial do monorepo (backend, frontend React/Vite e infra)
- [x] Postgres + pgvector rodando no Docker Compose, com schema inicial, pgvector e RLS por tenant
- [x] LangGraph "hello world": grafo com 1 nó de modelo, incluindo teste real com Ollama `qwen3:14b`
- [x] Cliente de ingestão Langfuse integrado ao grafo e stack self-hosted local iniciado via Docker Compose

### Fase 1 — Engine de agente (o core técnico)
- [x] Definição declarativa de agente (schema JSON/Pydantic)
- [x] Interpretador: definição → grafo LangGraph dinâmico
- [x] Nó de roteamento de modelo (ex: pergunta simples → modelo barato, complexa → modelo forte)
- [x] Loop **plan → act → reflect**: o agente planeja, executa tool, reflete se resolveu, decide continuar ou responder
- [x] Checkpointer Postgres (memória de curto prazo por thread)
- [x] Tool calling com sandbox (nunca `eval()` direto do input do usuário)

### Fase 2 — RAG e memória de longo prazo
- [x] Ingestão de documentos → chunking → embeddings → pgvector
- [x] Nó de retrieval no grafo (RAG condicional: só busca se precisar)
- [x] Extração de memória de longo prazo (fatos relevantes por usuário, com embedding)
- [x] Estratégia de "esquecimento"/TTL de memória

### Fase 3 — Builder visual (React)
- [x] Canvas visual de nós do agente (prompt, tool, RAG, guardrail)
- [x] Serialização do canvas → definição declarativa do agente
- [x] Chat sandbox para testar o agente antes de publicar
- [x] Preview de trace em tempo real (dashboard local de execução e passos do runtime)

### Fase 4 — Observabilidade e avaliação (o que separa hobby de produção)
- [x] Trace local do runtime visível no frontend (passos, status e memória usada)
- [x] Instrumentação opcional do run em Langfuse: input, output, modelo e registro de geração
- [x] Todo run instrumentado no Langfuse: input, output, custo local zero, latência e tokens
- [x] Dataset JSON versionado de avaliação (`backend/evals/datasets`)
- [x] Avaliador determinístico com regras `exact`, `contains` e `not_contains`
- [x] Comparação contra baseline com detecção de queda na taxa de aprovação

### Fase 5 — Workflows multiagente
- [x] Contratos de workflow, nós, arestas e artefatos.
- [x] Executor linear em memória reutilizando agentes salvos.
- [x] Nós de `agent` e `tool` no executor, com artefatos tipados por etapa.
- [x] Tool de transcrição local com `faster-whisper`, carregamento lazy e suporte a WAV, MP3, OGG e Opus.
- [x] Upload multipart de áudio com limite de 25 MB e limpeza do arquivo temporário.
- [x] API síncrona `POST /v1/workflows/run`.
- [x] Histórico pai/filho com tokens, custos, duração e traces persistidos.
- [x] Persistência de definições de workflow com versionamento automático.
- [x] API de workflows: salvar, listar, carregar e apagar definições.
- [x] Canvas visual de workflows lineares com seleção, adição, remoção, reordenação e gerenciamento de workflows salvos.
- [x] Catálogo de tools com metadados e seletor dinâmico de nós `tool` no canvas (`GET /v1/tools`).
- [x] Persistência de artefatos e referências aos arquivos de entrada em storage S3, com metadados e vínculos aos runs no Postgres.
- [x] Normalização de artifacts e adapters registrados para transcrição e invocação de visão, compartilhando transcrição entre API e workflow.
- [x] Contratos JSON Schema para entrada de workflow e entrada/saída de nós; validação de referências entre nós antes da execução linear.
- [x] Workflow de manutenção versionado no runtime geral, com etapas `tool` → `agent` → `tool` para texto, áudio e imagem; a fachada HTTP e o contrato `1.0` foram preservados ([roadmap](docs/maintenance-service-extractor-roadmap.md)).
- [~] Capacidade reutilizável `artifacts.to_text` compartilha transcrição e leitura de texto em imagens; falta demonstrar um segundo domínio e configurar processors diretamente no builder.
- [ ] Branching, transforms, conditions e approvals no canvas.
- [ ] Execução assíncrona, retries e retomada por checkpoint.

### Fase 6 — Multi-tenancy, segurança e produção
- [ ] Auth (JWT) + isolamento por tenant (RLS no Postgres)
- [ ] Rate limiting por agente/tenant
- [ ] Guardrails: validação de input/output (PII, prompt injection, conteúdo proibido)
- [ ] Sandbox real de execução de tools (container efêmero, sem acesso à rede por padrão)
- [ ] Deploy (Docker Compose → depois Kubernetes, se quiser ir além)

### Fase 7 — Polimento de portfólio
- [ ] README com GIF/vídeo demo
- [ ] Agente de exemplo pronto (ex: assistente de suporte com RAG sobre uma FAQ)
- [ ] Documentação de arquitetura (diagramas, decisões técnicas — ADRs)
- [ ] Post/artigo explicando as decisões técnicas (ótimo pra portfólio)

---

## 6. Boas práticas de AI Engineering a aplicar (e citar no repo)

1. **Prompts versionados, não hardcoded** — trate prompt como código: versão, changelog, testes de regressão.
2. **Avaliação contínua (evals)** — todo agente precisa de um dataset mínimo de casos de teste antes de "publicar". Sem eval, você não sabe se uma mudança de prompt melhorou ou piorou.
3. **Observabilidade desde o dia 1** — cada execução rastreável: input, output, tokens, custo, latência, decisões do roteador. Sem isso, debugar agente é adivinhação.
4. **Guardrails em duas pontas** — valide input (prompt injection, PII) e output (formato, conteúdo, alucinação óbvia) antes de devolver ao usuário.
5. **Least privilege em tools** — cada agente só tem acesso às tools que precisa; nunca execução de código arbitrário sem sandbox isolado.
6. **Custo como métrica de primeira classe** — trackear tokens/custo por run, não só depois que a fatura chegar.
7. **Determinismo onde dá** — regras/validações simples resolvidas com código (não LLM) sempre que possível; use o LLM só onde há ambiguidade real.
8. **Memória com limites explícitos** — defina o que entra na memória de longo prazo e por quanto tempo; memória sem curadoria vira ruído (e risco de vazamento entre sessões).
9. **Human-in-the-loop nos pontos certos** — ações irreversíveis (enviar email, deletar dado) passam por confirmação, usando os *interrupts* do LangGraph.
10. **Testes de regressão de agente** — trate o comportamento do agente como testável: dado input X, o agente deve (ou não deve) chamar a tool Y.

---

## 7. Estrutura sugerida do repositório

```
agentforge/
├── backend/
│   ├── app/
│   │   ├── api/            # rotas FastAPI
│   │   ├── graph/          # definição e interpretador do LangGraph
│   │   ├── models/         # schemas Pydantic + SQLAlchemy
│   │   ├── rag/            # ingestão, chunking, retrieval
│   │   ├── memory/         # short/long term memory
│   │   └── guardrails/     # validação input/output
│   └── tests/
├── frontend/
│   ├── src/
│   │   ├── builder/        # canvas React Flow
│   │   ├── chat/           # sandbox de teste
│   │   └── dashboard/      # traces/custos
├── docker-compose.yml      # postgres, langfuse, backend, frontend
├── migrations/             # schema changes
└── docs/
    ├── architecture.md
    └── adr/                 # Architecture Decision Records
```

---

## 8. Próximo passo imediato

A **Fase 5** já possui execução, tools, catálogo de tools, transcrição e persistência de definições. O próximo avanço é evoluir o canvas linear para suportar transforms, validação de schemas, branching, condições, aprovações humanas e execução assíncrona com retries e checkpoint. O MCP continua separado como provider: suas capacidades serão publicadas no mesmo catálogo, mas executadas pelo gateway MCP com allowlist própria.

## Observabilidade: frontend vs Langfuse

Existem duas camadas distintas:

- **Frontend UI**: mostra o trace local do runtime em tempo real. Ele lê os passos retornados pelo backend (`status`, `steps`, `memories_used`) e monta a visualização de execução do agente.
- **Langfuse**: é a camada de observabilidade externa, self-hosted, para registrar execuções, gerações, modelos e dados de avaliação. Ele é opcional e só entra em ação quando as chaves do Langfuse estão configuradas no ambiente.

Em outras palavras, a tela do frontend não é o Langfuse; ela é uma representação local do que aconteceu no runtime. O Langfuse complementa isso com armazenamento, histórico e métricas mais robustas para análise e avaliação.

Se as variáveis `LANGFUSE_PUBLIC_KEY` e `LANGFUSE_SECRET_KEY` não estiverem presentes, o runtime continua funcionando e a UI continua exibindo os passos locais; apenas o envio para Langfuse fica desabilitado.

---

## 9. Fundação implementada

O esqueleto executável em `backend/` inclui schema declarativo Pydantic, runtime com o fluxo `memory -> plan -> act -> reflect`, workflows multiagente lineares com artefatos e histórico pai/filho, regras de entrada e saída, registro controlado de tools, gateway MCP com allowlist, uma API FastAPI, um grafo LangGraph mínimo com adaptador para Ollama, suporte a RAG e memória de longo prazo.

No frontend, agora há um builder visual em React com edição de prompt, toggles de nós, sandbox de execução e painel de trace em tempo real do runtime. Também foram incluídos testes do fluxo, bloqueio por regra, confirmação de tools sensíveis, isolamento de memória por usuário, execução do grafo com modelo local, instrumentação opcional para Langfuse, busca de documentos relevantes pelo contexto do usuário e expiração de fatos de memória por TTL. O PostgreSQL com pgvector está configurado em `docker-compose.yml`.

Legenda do roadmap: `[x]` concluído, `[~]` parcialmente concluído, `[ ]` pendente.

### Executar localmente

```bash
uv sync --extra dev
docker compose up -d
uv run uvicorn app.main:app --app-dir backend --reload
```

Para habilitar a transcrição local de áudio, instale também o extra `speech`:

```bash
uv sync --extra dev --extra speech
```

O modelo pode ser configurado com `WHISPER_MODEL`, `WHISPER_DEVICE` e `WHISPER_COMPUTE_TYPE`. Os padrões são `small`, `cpu` e `int8`. O modelo é carregado somente na primeira transcrição.

Para habilitar o tracing, copie `.env.example` para `.env` e preencha as chaves do Langfuse. O Compose na raiz carrega esse `.env` automaticamente. Para usar o modelo `gpt-6-luna` do workflow de manutenção, configure também `OPEN_AI_API_KEY` ou `OPENAI_API_KEY`. Sem as duas chaves do Langfuse, o cliente permanece desabilitado. O painel local do Langfuse fica em `http://localhost:3001`.

Para aplicar o schema inicial no Postgres da Edda Agents:

```powershell
Get-Content migrations\001_initial.sql | docker compose exec -T postgres psql -U edda_agents -d edda_agents -v ON_ERROR_STOP=1
```

Para aplicar a migration de historico e observabilidade:

```powershell
Get-Content migrations\002_observability.sql | docker compose exec -T postgres psql -U edda_agents -d edda_agents -v ON_ERROR_STOP=1
```

Para aplicar a migration de workflows:

```powershell
Get-Content migrations\003_workflows.sql | docker compose exec -T postgres psql -U edda_agents -d edda_agents -v ON_ERROR_STOP=1
```

Para aplicar a migration de definições persistidas de workflows:

```powershell
Get-Content migrations\004_workflows_definitions.sql | docker compose exec -T postgres psql -U edda_agents -d edda_agents -v ON_ERROR_STOP=1
```

Para aplicar as migrations de artifacts e de moeda/custo dos runs:

```powershell
Get-Content migrations\005_artifacts.sql | docker compose exec -T postgres psql -U edda_agents -d edda_agents -v ON_ERROR_STOP=1
Get-Content migrations\006_run_cost_currency.sql | docker compose exec -T postgres psql -U edda_agents -d edda_agents -v ON_ERROR_STOP=1
```

Endpoints principais de workflows:

- `POST /v1/workflows` — salva ou atualiza uma definição e incrementa sua versão.
- `GET /v1/workflows` — lista workflows salvos.
- `GET /v1/workflows/{workflow_id}` — carrega uma definição.
- `DELETE /v1/workflows/{workflow_id}` — remove uma definição.
- `POST /v1/workflows/run` — executa um workflow linear.
- `POST /v1/tools/transcribe` — recebe WAV, MP3, OGG ou Opus via multipart e retorna um artefato de transcrição.
- `GET /v1/tools` — lista tools disponíveis, origem, schema de entrada e tipo de artefato de saída.

Para iniciar a sandbox React em desenvolvimento:

```bash
cd frontend
npm install
npm run dev
```

A sandbox fica em `http://localhost:5173` e consome a API em `http://localhost:8000`.

Os testes backend podem ser executados com:

```bash
uv run pytest -q
```

Para subir o ambiente completo containerizado, incluindo backend e frontend:

```bash
docker compose up --build -d
```

O projeto Docker usa o nome `edda-agents`, então os containers aparecem como `edda-agents-backend-1`, `edda-agents-frontend-1` e assim por diante. URLs locais: frontend em `http://localhost:5173`, API em `http://localhost:8000` e Langfuse em `http://localhost:3001`.

O storage de objetos local usa `rclone serve s3` (experimental); os dados ficam no volume `rclone_s3_data`.

API: `GET /health`, `POST /v1/agents/run`, `POST /v1/maintenance/extractions` (extração estruturada de manutenção), `POST /v1/artifacts` (upload de áudio/imagem), `POST /v1/artifacts/text`, `POST /v1/tools/transcribe`, `POST /v1/workflows/run`, além do CRUD em `/v1/workflows`.

Para executar a avaliação versionada contra o runtime real sem usar um provedor externo:

```bash
agent-eval --model local-deterministic --min-pass-rate 1.0
```

Também é possível testar um modelo configurado localmente com `--model qwen3:14b` ou `--model gpt-4o-mini`. Esses modos podem consumir recursos ou créditos; o CI usa somente o modelo determinístico.
