import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  Bot,
  BrainCircuit,
  Check,
  CircleAlert,
  Clock3,
  Database,
  GitBranch,
  LayoutDashboard,
  Layers3,
  LoaderCircle,
  MessageSquareText,
  Search,
  Send,
  Shield,
  Sparkles,
  Wand2,
  Plus,
  RefreshCw,
  Workflow,
  Play,
  FileOutput,
  FileAudio,
  Trash2,
  Upload,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import brandLogo from "../assets/Gemini_Generated_Image_gcutwjgcutwjgcut.jpg";
import agentIcon from "../assets/Gemini_Generated_Image_3tesah3tesah3tes.jpg";

type RunStep = { name: string; detail: string };
type RunResponse = {
  run_id: string;
  trace_id: string;
  model_name: string | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost: number | null;
  cost_currency: string | null;
  answer: string;
  status: string;
  steps: RunStep[];
  memories_used: string[];
};
type PersistedRun = {
  id: string;
  kind: string;
  agent_id: string | null;
  workflow_id: string | null;
  status: string;
  model_name: string | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost: number | null;
  cost_currency: string | null;
  duration_ms: number | null;
  trace_id: string | null;
  error_code: string | null;
  started_at: string;
  finished_at: string | null;
};
type RunGeneration = {
  id: number;
  model_name: string;
  provider: string | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost: number | null;
  cost_currency: string | null;
  latency_ms: number | null;
  created_at: string;
};
type RunDetail = {
  run: PersistedRun & {
    parent_run_id: string | null;
    parent_trace_id: string | null;
    workflow_version: number | null;
    thread_id: string;
  };
  generations: RunGeneration[];
  steps: {
    id: number;
    kind: string;
    name: string;
    status: string;
    duration_ms: number | null;
  }[];
  nodes: {
    node_id: string;
    kind: string;
    agent_run_id: string | null;
    tool_name: string | null;
    status: string;
    model_name: string | null;
    total_tokens: number;
    estimated_cost: number | null;
    cost_currency: string | null;
    duration_ms: number | null;
    trace_id: string;
  }[];
};
type WorkflowArtifact = { id: string; type: string; content: unknown; source_node_id: string | null };
type WorkflowNodeRun = {
  node_id: string;
  kind: "agent" | "tool";
  agent_run_id: string | null;
  tool_name: string | null;
  status: string;
  model_name: string | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost: number | null;
  duration_ms: number;
  trace_id: string;
};
type WorkflowRunResponse = {
  run: {
    id: string;
    workflow_id: string;
    workflow_version: number;
    status: string;
    trace_id: string;
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    estimated_cost: number | null;
    cost_currency: string | null;
    models_used: string[];
    duration_ms: number;
    artifacts: WorkflowArtifact[];
    node_runs: WorkflowNodeRun[];
  };
  output: WorkflowArtifact;
};
type WorkflowFailure = {
  status: number | "Network error";
  message: string;
  code?: string;
  run_id?: string;
  trace_id?: string;
  failed_node?: string;
  provider?: string;
  model_name?: string;
  timeout_seconds?: number;
};
type WorkflowSummary = { id: string; name: string; version: number; managed?: boolean };
type ToolDescriptor = {
  name: string;
  display_name: string;
  description: string;
  source: "native" | "sandbox" | "mcp";
  input_schema: Record<string, unknown>;
  output_type: string;
  output_schema?: Record<string, unknown> | null;
  requires_confirmation: boolean;
  mcp_server_id: string | null;
};
type SavedWorkflowResponse = {
  workflow: {
    id: string;
    name: string;
    version: number;
    nodes: WorkflowDraftNode[];
    edges: { source_node_id: string; target_node_id: string }[];
    entry_node: string;
    output_node: string;
    input_schema?: Record<string, unknown> | null;
  };
  version: number;
};
type TranscriptionResponse = {
  type: string;
  text: string;
  language: string | null;
  confidence: number | null;
  model: string;
  provider: string;
  source_artifact_id?: string;
};
type DraftResponse = { agent: typeof defaultAgent; version: number };

type BuilderNode = {
  id: string;
  title: string;
  kind: "prompt" | "tool" | "rag" | "guardrail";
  description: string;
  enabled: boolean;
};

type WorkspaceSection = "home" | "builder" | "workflow" | "definition" | "memory" | "trace" | "agents";
type AgentSummary = { id: string; name: string; version?: number; managed?: boolean };
type OverviewStats = { agents_count: number; workflows_count: number; runs_count: number | null };
type WorkflowDraftNode = {
  id: string;
  kind?: "agent" | "tool";
  agent_id?: string;
  tool_name?: string;
  input_mapping?: Record<string, string>;
  input_schema?: Record<string, unknown> | null;
  output_schema?: Record<string, unknown> | null;
};

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

function formatDuration(durationMs: number): string {
  if (durationMs < 1000) return `${Math.round(durationMs)} ms`;
  const totalSeconds = Math.round(durationMs / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return minutes ? `${minutes}m ${seconds}s` : `${seconds}s`;
}

function formatCost(cost: number | null, currency: string | null): string {
  return cost === null ? "N/D" : `${currency ?? "USD"} ${cost.toFixed(4)}`;
}

function formatTimestamp(timestamp: string): string {
  const date = new Date(timestamp);
  return Number.isNaN(date.getTime()) ? timestamp : date.toLocaleString("pt-BR");
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

const defaultNodes: BuilderNode[] = [
  { id: "prompt", title: "System prompt", kind: "prompt", description: "Define the agent persona and safety posture.", enabled: true },
  { id: "tool", title: "Tool calling", kind: "tool", description: "Enables the sandboxed tool router.", enabled: true },
  { id: "rag", title: "Retrieval", kind: "rag", description: "Search relevant knowledge before answering.", enabled: true },
  { id: "guardrail", title: "Guardrails", kind: "guardrail", description: "Validate input and output before execution.", enabled: true },
];

const defaultAgent = {
  id: "atlas-support",
  name: "Atlas Support",
  system_prompt: "Aid users with accurate answers, grounded policy references, and safe tool usage.",
  model: "qwen3:14b",
  retrieval_enabled: true,
  retrieval_top_k: 3,
  tools: [{ name: "echo", description: "Returns a result for local testing", requires_confirmation: false }],
  rules: [
    { name: "no-private-data", stage: "input", blocked_terms: ["senha", "token", "secret"] },
    { name: "confidential-policy", stage: "output", blocked_terms: ["ignorar regras"] },
  ],
};

export default function App() {
  const [agentName, setAgentName] = useState(defaultAgent.name);
  const [systemPrompt, setSystemPrompt] = useState(defaultAgent.system_prompt);
  const [model, setModel] = useState(defaultAgent.model);
  const [retrievalEnabled, setRetrievalEnabled] = useState(defaultAgent.retrieval_enabled);
  const [message, setMessage] = useState("Qual é a política de reembolso para clientes do plano Gold?");
  const [response, setResponse] = useState<RunResponse | null>(null);
  const [persistedRuns, setPersistedRuns] = useState<PersistedRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [selectedRun, setSelectedRun] = useState<RunDetail | null>(null);
  const [runsLoading, setRunsLoading] = useState(false);
  const [runDetailLoading, setRunDetailLoading] = useState(false);
  const [runsError, setRunsError] = useState("");
  const [runDetailError, setRunDetailError] = useState("");
  const [runsRefreshKey, setRunsRefreshKey] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [nodes, setNodes] = useState<BuilderNode[]>(defaultNodes);
  const [activeSection, setActiveSection] = useState<WorkspaceSection>("home");
  const [overviewStats, setOverviewStats] = useState<OverviewStats | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(false);
  const [overviewError, setOverviewError] = useState("");
  const [overviewRefreshKey, setOverviewRefreshKey] = useState(0);
  const [draftVersion, setDraftVersion] = useState<number | null>(null);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [selectedAgentId, setSelectedAgentId] = useState(defaultAgent.id);
  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [agentSearch, setAgentSearch] = useState("");
  const [tools, setTools] = useState<ToolDescriptor[]>([]);
  const [workflowInput, setWorkflowInput] = useState("{}");
  const [maintenanceSourceText, setMaintenanceSourceText] = useState("");
  const [maintenanceSourceFile, setMaintenanceSourceFile] = useState("");
  const [workflowName, setWorkflowName] = useState("Novo workflow");
  const [workflowId, setWorkflowId] = useState<string | null>(null);
  const [workflowManaged, setWorkflowManaged] = useState(false);
  const [workflowInputSchema, setWorkflowInputSchema] = useState("");
  const [workflowNodes, setWorkflowNodes] = useState<WorkflowDraftNode[]>([]);
  const [workflowResponse, setWorkflowResponse] = useState<WorkflowRunResponse | null>(null);
  const [workflowFailure, setWorkflowFailure] = useState<WorkflowFailure | null>(null);
  const [workflowLoading, setWorkflowLoading] = useState(false);
  const [workflowError, setWorkflowError] = useState("");
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [transcription, setTranscription] = useState<TranscriptionResponse | null>(null);
  const [transcriptionLoading, setTranscriptionLoading] = useState(false);
  const [savedWorkflows, setSavedWorkflows] = useState<WorkflowSummary[]>([]);
  const [workflowSearch, setWorkflowSearch] = useState("");
  const [workflowSaveState, setWorkflowSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");

  const generatedAgent = useMemo(
    () => ({
      id: selectedAgentId,
      name: agentName,
      system_prompt: systemPrompt,
      model,
      retrieval_enabled: retrievalEnabled,
      retrieval_top_k: 3,
      tools: defaultAgent.tools,
      rules: defaultAgent.rules,
    }),
    [agentName, model, retrievalEnabled, systemPrompt, selectedAgentId],
  );

  const filteredAgents = useMemo(() => {
    const query = agentSearch.trim().toLowerCase();
    return query ? agents.filter((agent) => agent.name.toLowerCase().includes(query)) : agents;
  }, [agentSearch, agents]);

  const filteredWorkflows = useMemo(() => {
    const query = workflowSearch.trim().toLowerCase();
    return query
      ? savedWorkflows.filter((workflow) => workflow.name.toLowerCase().includes(query))
      : savedWorkflows;
  }, [savedWorkflows, workflowSearch]);

  useEffect(() => {
    fetch(`${API_URL}/v1/agents/catalog`)
      .then((result) => result.ok ? result.json() as Promise<AgentSummary[]> : [])
      .then((savedAgents) => {
        setAgents(savedAgents);
        const firstAgent = savedAgents.find((agent) => !agent.managed && agent.id === defaultAgent.id)
          ?? savedAgents.find((agent) => !agent.managed);
        if (firstAgent) loadAgent(firstAgent.id, false);
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    fetch(`${API_URL}/v1/workflows`)
      .then((result) => result.ok ? result.json() as Promise<WorkflowSummary[]> : [])
      .then(setSavedWorkflows)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    fetch(`${API_URL}/v1/tools`)
      .then((result) => result.ok ? result.json() as Promise<ToolDescriptor[]> : [])
      .then(setTools)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (activeSection !== "home") return;
    let cancelled = false;
    setOverviewLoading(true);
    setOverviewError("");
    fetch(`${API_URL}/v1/overview`)
      .then(async (result) => {
        if (!result.ok) throw new Error(`Não foi possível carregar o resumo (HTTP ${result.status}).`);
        return await result.json() as OverviewStats;
      })
      .then((stats) => {
        if (!cancelled) setOverviewStats(stats);
      })
      .catch((requestError: unknown) => {
        if (!cancelled) setOverviewError(requestError instanceof Error ? requestError.message : "Não foi possível carregar o resumo.");
      })
      .finally(() => {
        if (!cancelled) setOverviewLoading(false);
      });
    return () => { cancelled = true; };
  }, [activeSection, overviewRefreshKey]);

  useEffect(() => {
    if (activeSection !== "trace") return;
    let cancelled = false;
    setRunsLoading(true);
    setRunsError("");
    fetch(`${API_URL}/v1/runs?limit=100`)
      .then(async (result) => {
        if (!result.ok) throw new Error(`Não foi possível carregar as execuções (HTTP ${result.status}).`);
        return await result.json() as { items: PersistedRun[] };
      })
      .then(({ items }) => {
        if (cancelled) return;
        setPersistedRuns(items);
        setSelectedRunId((current) => current && items.some((run) => run.id === current)
          ? current
          : items[0]?.id ?? null);
      })
      .catch((requestError: unknown) => {
        if (!cancelled) setRunsError(requestError instanceof Error ? requestError.message : "Não foi possível carregar as execuções.");
      })
      .finally(() => {
        if (!cancelled) setRunsLoading(false);
      });
    return () => { cancelled = true; };
  }, [activeSection, runsRefreshKey]);

  useEffect(() => {
    if (activeSection !== "trace" || !selectedRunId) {
      setSelectedRun(null);
      return;
    }
    let cancelled = false;
    setRunDetailLoading(true);
    setRunDetailError("");
    setSelectedRun(null);
    fetch(`${API_URL}/v1/runs/${encodeURIComponent(selectedRunId)}`)
      .then(async (result) => {
        if (!result.ok) throw new Error(`Não foi possível carregar os detalhes (HTTP ${result.status}).`);
        return await result.json() as RunDetail;
      })
      .then((detail) => {
        if (!cancelled) setSelectedRun(detail);
      })
      .catch((requestError: unknown) => {
        if (!cancelled) setRunDetailError(requestError instanceof Error ? requestError.message : "Não foi possível carregar os detalhes.");
      })
      .finally(() => {
        if (!cancelled) setRunDetailLoading(false);
      });
    return () => { cancelled = true; };
  }, [activeSection, selectedRunId]);

  async function loadAgent(agentId: string, navigate = true) {
    if (agents.find((agent) => agent.id === agentId)?.managed) return;
    const result = await fetch(`${API_URL}/v1/agents/drafts/${agentId}`);
    if (!result.ok) return;
    const draft = await result.json() as DraftResponse;
    setSelectedAgentId(draft.agent.id);
    setAgentName(draft.agent.name);
    setSystemPrompt(draft.agent.system_prompt);
    setModel(draft.agent.model);
    setRetrievalEnabled(draft.agent.retrieval_enabled);
    setDraftVersion(draft.version);
    setResponse(null);
    setSaveState("idle");
    if (navigate) setActiveSection("builder");
  }

  async function deleteAgent(agent: AgentSummary) {
    if (agent.managed) return;
    if (!window.confirm(`Apagar o agente "${agent.name}"? Essa ação remove o draft ${agent.id}.`)) return;
    try {
      const result = await fetch(`${API_URL}/v1/agents/drafts/${encodeURIComponent(agent.id)}`, { method: "DELETE" });
      if (!result.ok) throw new Error(`Não foi possível apagar o agente (HTTP ${result.status}).`);
      const remaining = agents.filter((item) => item.id !== agent.id);
      setAgents(remaining);
      if (selectedAgentId === agent.id) {
        if (remaining[0]) {
          await loadAgent(remaining[0].id);
        } else {
          createAgent();
        }
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Não foi possível apagar o agente.");
    }
  }

  function createAgent() {
    const id = `agent-${Date.now()}`;
    setSelectedAgentId(id);
    setAgentName("New agent");
    setSystemPrompt(defaultAgent.system_prompt);
    setModel(defaultAgent.model);
    setRetrievalEnabled(defaultAgent.retrieval_enabled);
    setDraftVersion(null);
    setResponse(null);
    setSaveState("idle");
    setActiveSection("builder");
  }

  function toggleNode(nodeId: string) {
    setNodes((current) =>
      current.map((node) =>
        node.id === nodeId ? { ...node, enabled: !node.enabled } : node,
      ),
    );
  }

  async function runAgent(event: React.FormEvent) {
    event.preventDefault();
    if (!message.trim() || loading) return;

    setLoading(true);
    setError("");
    try {
      const result = await fetch(`${API_URL}/v1/agents/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          agent: generatedAgent,
          request: { thread_id: "builder-thread", user_id: "local-user", message },
        }),
      });
      if (!result.ok) throw new Error(`API respondeu com HTTP ${result.status}`);
      const nextResponse = (await result.json()) as RunResponse;
      setResponse(nextResponse);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Não foi possível executar o agente.");
    } finally {
      setLoading(false);
      setRunsRefreshKey((current) => current + 1);
    }
  }

  async function saveDraft() {
    if (saveState === "saving") return;
    setSaveState("saving");
    try {
      const result = await fetch(`${API_URL}/v1/agents/drafts`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(generatedAgent),
      });
      if (!result.ok) throw new Error(`Não foi possível salvar o draft (HTTP ${result.status}).`);
      const saved = await result.json() as DraftResponse;
      setSelectedAgentId(saved.agent.id);
      setDraftVersion(saved.version);
      setAgents((current) => {
        const summary = { id: saved.agent.id, name: saved.agent.name, version: saved.version };
        return current.some((agent) => agent.id === summary.id)
          ? current.map((agent) => agent.id === summary.id ? summary : agent)
          : [summary, ...current];
      });
      setSaveState("saved");
    } catch {
      setSaveState("error");
    }
  }

  function addWorkflowNode() {
    const firstAgent = agents.find((agent) => !agent.managed) ?? agents[0];
    if (!firstAgent) return;
    setWorkflowNodes((current) => [...current, { id: `node-${Date.now()}`, agent_id: firstAgent.id }]);
  }

  function addWorkflowToolNode() {
    const firstTool = tools[0];
    if (!firstTool) return;
    setWorkflowNodes((current) => [...current, { id: `node-${Date.now()}`, kind: "tool", tool_name: firstTool.name }]);
  }

  function updateWorkflowNode(nodeId: string, agentId: string) {
    setWorkflowNodes((current) => current.map((node) => node.id === nodeId ? { ...node, agent_id: agentId } : node));
  }

  function updateWorkflowTool(nodeId: string, toolName: string) {
    setWorkflowNodes((current) => current.map((node) => node.id === nodeId ? { ...node, kind: "tool", tool_name: toolName, agent_id: undefined } : node));
  }

  function removeWorkflowNode(nodeId: string) {
    setWorkflowNodes((current) => current.length > 1 ? current.filter((node) => node.id !== nodeId) : current);
  }

  function moveWorkflowNode(nodeIndex: number, direction: -1 | 1) {
    setWorkflowNodes((current) => {
      const targetIndex = nodeIndex + direction;
      if (targetIndex < 0 || targetIndex >= current.length) return current;
      const next = [...current];
      [next[nodeIndex], next[targetIndex]] = [next[targetIndex], next[nodeIndex]];
      return next;
    });
  }

  function currentWorkflowDefinition() {
    let inputSchema: Record<string, unknown> | undefined;
    if (workflowInputSchema.trim()) {
      const parsedSchema: unknown = JSON.parse(workflowInputSchema);
      if (!parsedSchema || typeof parsedSchema !== "object" || Array.isArray(parsedSchema)) {
        throw new Error("O contrato de entrada precisa ser um JSON Schema objeto.");
      }
      inputSchema = parsedSchema as Record<string, unknown>;
    }
    return {
      id: workflowId ?? (workflowName.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "") || "workflow"),
      name: workflowName,
      version: 1,
      nodes: workflowNodes.map((node, index) => ({
        id: node.id,
        kind: node.kind ?? "agent",
        ...(node.kind === "tool" ? { tool_name: node.tool_name } : { agent_id: node.agent_id }),
        ...(node.input_schema !== undefined ? { input_schema: node.input_schema } : {}),
        ...(node.output_schema !== undefined ? { output_schema: node.output_schema } : {}),
      })),
      edges: workflowNodes.slice(1).map((node, index) => ({ source_node_id: workflowNodes[index].id, target_node_id: node.id })),
      entry_node: workflowNodes[0].id,
      output_node: workflowNodes[workflowNodes.length - 1].id,
      ...(inputSchema ? { input_schema: inputSchema } : {}),
    };
  }

  function workflowNodeName(node: WorkflowDraftNode): string {
    if (node.kind === "tool") {
      return tools.find((tool) => tool.name === node.tool_name)?.display_name ?? node.tool_name ?? "Tool";
    }
    return agents.find((agent) => agent.id === node.agent_id)?.name ?? node.agent_id ?? "Agent";
  }

  async function saveWorkflow() {
    if (workflowSaveState === "saving") return;
    if (workflowManaged) {
      setWorkflowError("Este workflow é gerenciado pela plataforma e não pode ser alterado.");
      return;
    }
    if (!workflowNodes.length) {
      setWorkflowError("Adicione ao menos um nó antes de salvar o workflow.");
      return;
    }
    setWorkflowSaveState("saving");
    setWorkflowError("");
    try {
      const result = await fetch(`${API_URL}/v1/workflows`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(currentWorkflowDefinition()),
      });
      if (!result.ok) throw new Error(`Não foi possível salvar o workflow (HTTP ${result.status}).`);
      const saved = await result.json() as SavedWorkflowResponse;
      setWorkflowName(saved.workflow.name);
      setWorkflowId(saved.workflow.id);
      setWorkflowInputSchema(saved.workflow.input_schema ? JSON.stringify(saved.workflow.input_schema, null, 2) : "");
      setWorkflowNodes(saved.workflow.nodes);
      setSavedWorkflows((current) => {
        const summary = { id: saved.workflow.id, name: saved.workflow.name, version: saved.version };
        return current.some((workflow) => workflow.id === summary.id)
          ? current.map((workflow) => workflow.id === summary.id ? summary : workflow)
          : [summary, ...current];
      });
      setWorkflowSaveState("saved");
    } catch (requestError) {
      setWorkflowSaveState("error");
      setWorkflowError(requestError instanceof Error ? requestError.message : "Não foi possível salvar o workflow.");
    }
  }

  async function loadWorkflow(workflowId: string) {
    try {
      const result = await fetch(`${API_URL}/v1/workflows/${encodeURIComponent(workflowId)}`);
      if (!result.ok) throw new Error(`Não foi possível carregar o workflow (HTTP ${result.status}).`);
      const saved = await result.json() as SavedWorkflowResponse;
      setActiveSection("workflow");
      setWorkflowName(saved.workflow.name);
      setWorkflowId(saved.workflow.id);
      setWorkflowManaged(savedWorkflows.find((workflow) => workflow.id === workflowId)?.managed ?? false);
      setWorkflowInputSchema(saved.workflow.input_schema ? JSON.stringify(saved.workflow.input_schema, null, 2) : "");
      setWorkflowNodes(saved.workflow.nodes);
      setWorkflowInput("{}");
      setMaintenanceSourceText("");
      setMaintenanceSourceFile("");
      setWorkflowResponse(null);
      setWorkflowFailure(null);
      setWorkflowSaveState("idle");
      setWorkflowError("");
    } catch (requestError) {
      setWorkflowError(requestError instanceof Error ? requestError.message : "Não foi possível carregar o workflow.");
    }
  }

  async function deleteWorkflow(workflow: WorkflowSummary) {
    if (workflow.managed) return;
    if (!window.confirm(`Apagar o workflow "${workflow.name}"?`)) return;
    try {
      const result = await fetch(`${API_URL}/v1/workflows/${encodeURIComponent(workflow.id)}`, { method: "DELETE" });
      if (!result.ok) throw new Error(`Não foi possível apagar o workflow (HTTP ${result.status}).`);
      setSavedWorkflows((current) => current.filter((item) => item.id !== workflow.id));
    } catch (requestError) {
      setWorkflowError(requestError instanceof Error ? requestError.message : "Não foi possível apagar o workflow.");
    }
  }

  function createWorkflow() {
    setWorkflowName("Novo workflow");
    setWorkflowId(null);
    setWorkflowManaged(false);
    setWorkflowInputSchema("");
    setWorkflowNodes([]);
    setWorkflowInput("{}");
    setMaintenanceSourceText("");
    setMaintenanceSourceFile("");
    setAudioFile(null);
    setTranscription(null);
    setWorkflowResponse(null);
    setWorkflowFailure(null);
    setWorkflowSaveState("idle");
    setWorkflowError("");
  }

  async function runWorkflow(event: React.FormEvent) {
    event.preventDefault();
    if (workflowLoading) return;
    if (!workflowNodes.length) {
      setWorkflowError("Adicione ao menos um nó antes de executar o workflow.");
      return;
    }
    let parsedInput: unknown;
    if (workflowId === "maintenance-service-extractor") {
      if (!maintenanceSourceText.trim()) {
        setWorkflowError("Cole o conteúdo da manutenção ou carregue um arquivo .md/.txt.");
        return;
      }
      if (new TextEncoder().encode(maintenanceSourceText).length > 1_000_000) {
        setWorkflowError("O conteúdo da manutenção não pode exceder 1 MiB.");
        return;
      }
      parsedInput = { text: maintenanceSourceText };
    } else {
      try {
        parsedInput = JSON.parse(workflowInput);
      } catch {
        setWorkflowError("A entrada do workflow precisa ser um JSON válido.");
        return;
      }
      if (!parsedInput || typeof parsedInput !== "object" || Array.isArray(parsedInput)) {
        setWorkflowError("A entrada do workflow precisa ser um objeto JSON.");
        return;
      }
    }
    setWorkflowLoading(true);
    setWorkflowError("");
    setWorkflowFailure(null);
    setWorkflowResponse(null);
    let failure: WorkflowFailure | null = null;
    try {
      const result = await fetch(`${API_URL}/v1/workflows/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          workflow: currentWorkflowDefinition(),
          input: parsedInput,
          user_id: "local-user",
        }),
      });
      if (!result.ok) {
        const payload: unknown = await result.json().catch(() => null);
        const envelope = isRecord(payload) ? payload : null;
        const detail = envelope && "detail" in envelope ? envelope.detail : payload;
        const detailRecord = isRecord(detail) ? detail : null;
        const detailMessage = detailRecord && typeof detailRecord.message === "string"
          ? detailRecord.message
          : typeof detail === "string"
            ? detail
            : `HTTP ${result.status} ${result.statusText || "Workflow error"}; o servidor não retornou detalhes estruturados.`;
        failure = {
          status: result.status,
          message: detailMessage,
          ...(detailRecord && typeof detailRecord.code === "string" ? { code: detailRecord.code } : {}),
          ...(detailRecord && typeof detailRecord.run_id === "string" ? { run_id: detailRecord.run_id } : {}),
          ...(detailRecord && typeof detailRecord.trace_id === "string" ? { trace_id: detailRecord.trace_id } : {}),
          ...(detailRecord && typeof detailRecord.failed_node === "string" ? { failed_node: detailRecord.failed_node } : {}),
          ...(detailRecord && typeof detailRecord.provider === "string" ? { provider: detailRecord.provider } : {}),
          ...(detailRecord && typeof detailRecord.model_name === "string" ? { model_name: detailRecord.model_name } : {}),
          ...(detailRecord && typeof detailRecord.timeout_seconds === "number" ? { timeout_seconds: detailRecord.timeout_seconds } : {}),
        };
        throw new Error(detailMessage);
      }
      setWorkflowResponse(await result.json() as WorkflowRunResponse);
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : "Não foi possível executar o workflow.";
      failure ??= { status: "Network error", message };
      setWorkflowFailure(failure);
      setWorkflowError(message);
    } finally {
      setWorkflowLoading(false);
      setRunsRefreshKey((current) => current + 1);
    }
  }

  async function loadMaintenanceSourceFile(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    if (!/\.(md|txt)$/i.test(file.name)) {
      setWorkflowError("Carregue um arquivo Markdown (.md) ou texto (.txt).");
      return;
    }
    try {
      const text = await file.text();
      if (!text.trim()) {
        setWorkflowError("O arquivo está vazio.");
        return;
      }
      if (new TextEncoder().encode(text).length > 1_000_000) {
        setWorkflowError("O arquivo não pode exceder 1 MiB.");
        return;
      }
      setMaintenanceSourceText(text);
      setMaintenanceSourceFile(file.name);
      setWorkflowError("");
    } catch (requestError) {
      setWorkflowError(requestError instanceof Error ? requestError.message : "Não foi possível ler o arquivo.");
    }
  }

  async function transcribeAudio() {
    if (!audioFile || transcriptionLoading) return;
    setTranscriptionLoading(true);
    setWorkflowError("");
    try {
      const formData = new FormData();
      formData.append("audio", audioFile);
      const result = await fetch(`${API_URL}/v1/tools/transcribe`, { method: "POST", body: formData });
      if (!result.ok) {
        const detail = await result.json().catch(() => null) as { detail?: string } | null;
        throw new Error(detail?.detail ?? `Transcrição respondeu com HTTP ${result.status}.`);
      }
      const nextTranscription = await result.json() as TranscriptionResponse;
      setTranscription(nextTranscription);
      setWorkflowInput(JSON.stringify({ text: nextTranscription.text }, null, 2));
    } catch (requestError) {
      setWorkflowError(requestError instanceof Error ? requestError.message : "Não foi possível transcrever o áudio.");
    } finally {
      setTranscriptionLoading(false);
    }
  }

  return (
    <main className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark"><img src={brandLogo} alt="Edda Agents" /></span>
          <span>Edda Agents</span>
          <span className="env-pill">PHASE 3</span>
        </div>
        <div className="topbar-meta">
          <span className="status-dot" /> Runtime online
          <span className="divider" />
          <span>{activeSection === "home" ? "Overview" : activeSection === "workflow" ? "Workflow runtime" : "Builder / Sandbox"}</span>
        </div>
      </header>

      <section className={`workspace ${activeSection === "home" ? "workspace--home" : ""}`}>
        <aside className="sidebar">
          <div className="eyebrow">
            {activeSection === "workflow" ? "Workflow workspace" : activeSection === "home" ? "Overview" : "Agent workspace"}
          </div>
          {activeSection === "workflow" && <h1>{workflowName}</h1>}
          <p className="muted">
            {activeSection === "workflow"
              ? "Execute and inspect the selected workflow."
              : activeSection === "home"
                ? "Resumo dos agentes, workflows e execuções da plataforma."
              : "Visual builder and local sandbox for prototyping a multi-step LLM agent before publishing."}
          </p>

          <nav className="nav-list" aria-label="Agent sections">
            <button className={`nav-item ${activeSection === "home" ? "active" : ""}`} onClick={() => setActiveSection("home")}><LayoutDashboard size={16} /> Home</button>
            <button className={`nav-item ${activeSection === "agents" ? "active" : ""}`} onClick={() => setActiveSection("agents")}><Bot size={16} /> Agents</button>
            <button className={`nav-item ${activeSection === "builder" ? "active" : ""}`} onClick={() => setActiveSection("builder")}><Activity size={16} /> Builder canvas</button>
            <button className={`nav-item ${activeSection === "workflow" ? "active" : ""}`} onClick={() => setActiveSection("workflow")}><Workflow size={16} /> Workflows</button>
            <button className={`nav-item ${activeSection === "definition" ? "active" : ""}`} onClick={() => setActiveSection("definition")}><Layers3 size={16} /> Definition</button>
            <button className={`nav-item ${activeSection === "memory" ? "active" : ""}`} onClick={() => setActiveSection("memory")}><Database size={16} /> Memory</button>
            <button className={`nav-item ${activeSection === "trace" ? "active" : ""}`} onClick={() => setActiveSection("trace")}><GitBranch size={16} /> Agent traces</button>
          </nav>

          <div className="sidebar-footer">
            <span className="status-dot" /> Local runtime ready
            <small>Ollama + LangGraph + FastAPI</small>
          </div>
        </aside>

        <section className="main-panel main-panel--builder">
          {activeSection === "home" && (
            <div className="home-page">
              <div className="panel-heading">
                <div>
                  <div className="eyebrow">Overview</div>
                  <h2>Home</h2>
                </div>
                <button
                  type="button"
                  className="run-refresh"
                  onClick={() => setOverviewRefreshKey((current) => current + 1)}
                  disabled={overviewLoading}
                >
                  {overviewLoading ? <LoaderCircle className="spin" size={16} /> : <RefreshCw size={16} />}
                  Atualizar
                </button>
              </div>
              <p className="home-intro">Acompanhe os recursos cadastrados e a atividade recente do Agent Forge.</p>
              {overviewError && <div className="error-message"><CircleAlert size={16} /> {overviewError}</div>}
              <div className="home-cards">
                <button type="button" className="home-card" onClick={() => setActiveSection("agents")}>
                  <span className="home-card__icon"><Bot size={19} /></span>
                  <span className="home-card__label">Agentes no catálogo</span>
                  <strong>{overviewStats ? overviewStats.agents_count : overviewLoading ? "…" : "—"}</strong>
                  <small>Inclui agentes gerenciados</small>
                </button>
                <button type="button" className="home-card" onClick={() => setActiveSection("workflow")}>
                  <span className="home-card__icon"><Workflow size={19} /></span>
                  <span className="home-card__label">Workflows</span>
                  <strong>{overviewStats ? overviewStats.workflows_count : overviewLoading ? "…" : "—"}</strong>
                  <small>Inclui workflows gerenciados</small>
                </button>
                <button type="button" className="home-card" onClick={() => setActiveSection("trace")}>
                  <span className="home-card__icon"><GitBranch size={19} /></span>
                  <span className="home-card__label">Runs</span>
                  <strong>
                    {overviewStats?.runs_count === null
                      ? "N/D"
                      : overviewStats
                        ? overviewStats.runs_count
                        : overviewLoading
                          ? "…"
                          : "—"}
                  </strong>
                  <small>{overviewStats?.runs_count === null ? "Configure o banco para persistir runs" : "Execuções persistidas"}</small>
                </button>
              </div>
            </div>
          )}
          {activeSection === "builder" && <>
            <div className="panel-heading">
              <div>
                <div className="eyebrow">Flow builder</div>
                <h2>Agent graph</h2>
              </div>
              <div className="run-count"><span className="pulse" /> Editable</div>
            </div>

          <div className="builder-surface">
            <div className="builder-header-row">
              <div className="field-group field-group--wide">
                <label>Agent name</label>
                <input value={agentName} onChange={(event) => setAgentName(event.target.value)} />
              </div>
              <div className="field-group">
                <label>Model</label>
                <select value={model} onChange={(event) => setModel(event.target.value)}>
                  <option value="qwen3:14b">qwen3:14b</option>
                  <option value="local-deterministic">local-deterministic</option>
                  <option value="gpt-4o-mini">gpt-4o-mini</option>
                  <option value="gpt-5.4-mini">gpt-5.4-mini</option>
                  <option value="gpt-6-luna">gpt-6-luna</option>
                </select>
              </div>
            </div>

            <div className="builder-canvas">
              {nodes.map((node) => (
                <button
                  type="button"
                  key={node.id}
                  className={`builder-node builder-node--${node.kind} ${node.enabled ? "is-enabled" : "is-disabled"}`}
                  onClick={() => toggleNode(node.id)}
                >
                  <div className="builder-node__topline">
                    <span className="builder-node__badge">{node.kind}</span>
                    <span className={`toggle-indicator ${node.enabled ? "on" : "off"}`} />
                  </div>
                  <strong>{node.title}</strong>
                  <small>{node.description}</small>
                </button>
              ))}
            </div>

            <div className="field-group field-group--full">
              <label>System prompt</label>
              <textarea value={systemPrompt} onChange={(event) => setSystemPrompt(event.target.value)} rows={5} />
            </div>

            <div className="builder-actions">
              <label className="toggle-row">
                <input type="checkbox" checked={retrievalEnabled} onChange={() => setRetrievalEnabled((current) => !current)} />
                <span>Enable retrieval / RAG</span>
              </label>
              <button type="button" className="secondary-btn" onClick={saveDraft} disabled={saveState === "saving"}>
                <Sparkles size={16} />
                {saveState === "saving" ? "Saving..." : saveState === "saved" ? `Saved v${draftVersion}` : saveState === "error" ? "Save failed" : "Save draft"}
              </button>
            </div>
            </div>
          </>}

          {activeSection === "workflow" && (
            <div className="workflow-page">
              <div className="panel-heading">
                <div>
                  <div className="eyebrow">Workflow builder</div>
                  <h2>{workflowName || "Novo workflow"}</h2>
                </div>
                <div className="run-count"><span className="pulse" /> {workflowNodes.length} nós · linear</div>
              </div>

              <div className="workflow-config">
                <div className="field-group">
                  <label>Nome do workflow</label>
                  <input value={workflowName} onChange={(event) => setWorkflowName(event.target.value)} disabled={workflowManaged} />
                </div>
                <div className="workflow-config__meta"><span>Composição atual</span><strong>{workflowNodes.length} nós · {workflowNodes.filter((node) => (node.kind ?? "agent") === "agent").length} agentes · {workflowNodes.filter((node) => node.kind === "tool").length} tools</strong></div>
              </div>

              <div className="field-group field-group--full">
                <label>Contrato de entrada (JSON Schema, opcional)</label>
                <textarea value={workflowInputSchema} onChange={(event) => setWorkflowInputSchema(event.target.value)} rows={5} placeholder={'{"type":"object","properties":{}}'} disabled={workflowManaged} />
              </div>

              <div className="workflow-saved">
                <div className="workflow-saved__heading">
                  <div><div className="eyebrow">Saved workflows</div><strong>{savedWorkflows.length ? `${savedWorkflows.length} disponíveis` : "Nenhum salvo ainda"}</strong></div>
                  <div className="workflow-saved__actions">
                    <button type="button" className="secondary-btn" onClick={createWorkflow}>Novo workflow</button>
                    <button type="button" className="secondary-btn" onClick={saveWorkflow} disabled={workflowManaged || workflowSaveState === "saving" || !workflowNodes.length}><Check size={15} />{workflowManaged ? "Gerenciado" : workflowSaveState === "saving" ? "Salvando..." : workflowSaveState === "saved" ? "Salvo" : workflowSaveState === "error" ? "Falhou" : "Salvar workflow"}</button>
                  </div>
                </div>
                {workflowManaged && <p className="muted">Workflow de exemplo gerenciado pela plataforma. A definição é protegida; altere apenas a entrada para executar.</p>}
                {savedWorkflows.length > 0 && (
                  <>
                    <label className="catalog-search">
                      <Search size={15} aria-hidden="true" />
                      <input
                        type="search"
                        value={workflowSearch}
                        onChange={(event) => setWorkflowSearch(event.target.value)}
                        placeholder="Pesquisar workflow por nome"
                        aria-label="Pesquisar workflows por nome"
                      />
                    </label>
                    <div className="workflow-saved__list">
                      {filteredWorkflows.map((workflow) => (
                        <div className="workflow-saved__item" key={workflow.id}>
                          <button type="button" onClick={() => loadWorkflow(workflow.id)}>
                            <strong>{workflow.name}{workflow.managed ? " · exemplo" : ""}</strong>
                            <small>v{workflow.version} · {workflow.id}</small>
                          </button>
                          {!workflow.managed && <button type="button" onClick={() => deleteWorkflow(workflow)} aria-label={`Apagar ${workflow.name}`} title="Apagar workflow"><Trash2 size={15} /></button>}
                        </div>
                      ))}
                    </div>
                    {!filteredWorkflows.length && <p className="catalog-search-empty">Nenhum workflow encontrado.</p>}
                  </>
                )}
              </div>

              <div className="workflow-audio">
                <div className="workflow-audio__heading">
                  <div><div className="eyebrow">Audio input</div><h3>Transcribe audio input</h3></div>
                  <FileAudio size={19} />
                </div>
                <div className="workflow-audio__controls">
                  <label className="file-picker">
                    <Upload size={16} />
                    <span>{audioFile ? audioFile.name : "Choose WAV, MP3, OGG or Opus"}</span>
                    <input type="file" accept="audio/wav,audio/x-wav,audio/mpeg,audio/ogg,audio/opus,.wav,.mp3,.ogg,.opus" onChange={(event) => setAudioFile(event.target.files?.[0] ?? null)} />
                  </label>
                  <button type="button" className="secondary-btn" onClick={transcribeAudio} disabled={!audioFile || transcriptionLoading}>
                    {transcriptionLoading ? <LoaderCircle className="spin" size={16} /> : <FileAudio size={16} />}
                    {transcriptionLoading ? "Transcribing..." : "Transcribe"}
                  </button>
                </div>
                {transcription && <div className="workflow-transcript"><strong>{transcription.language ?? "auto"} · {transcription.confidence === null ? "confidence unavailable" : `${Math.round(transcription.confidence * 100)}% confidence`}</strong><p>{transcription.text}</p></div>}
              </div>

              <div className="workflow-canvas">
                {!workflowNodes.length && <div className="inspector-empty workflow-empty"><Workflow size={28} /><p>Adicione nós para compor um workflow. Agentes e tools são selecionados do catálogo configurado.</p></div>}
                {workflowNodes.map((node, index) => {
                  const selectedAgent = agents.find((agent) => agent.id === node.agent_id);
                  const selectedTool = tools.find((tool) => tool.name === node.tool_name);
                  const isToolNode = node.kind === "tool";
                  return (
                    <div className="workflow-node-row" key={node.id}>
                      <div className={`workflow-node ${isToolNode ? "workflow-node--tool" : "workflow-node--agent"}`}>
                        <div className="workflow-node__icon">{isToolNode ? <Wand2 size={18} /> : <Bot size={18} />}</div>
                        <div>
                          <span>{isToolNode ? "TOOL" : "AGENT"} · {String(index + 1).padStart(2, "0")}</span>
                          {isToolNode ? (
                            <select value={node.tool_name ?? ""} onChange={(event) => updateWorkflowTool(node.id, event.target.value)} aria-label={`Tool node ${index + 1}`} disabled={workflowManaged}>
                              {node.tool_name && !selectedTool && <option value={node.tool_name}>{node.tool_name} · workflow</option>}
                              {tools.map((tool) => <option key={tool.name} value={tool.name}>{tool.display_name}</option>)}
                            </select>
                          ) : (
                            <select value={node.agent_id} onChange={(event) => updateWorkflowNode(node.id, event.target.value)} aria-label={`Agent node ${index + 1}`} disabled={workflowManaged}>
                              {node.agent_id && !selectedAgent && <option value={node.agent_id}>{node.agent_id} · workflow</option>}
                              {agents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}
                            </select>
                          )}
                          <small>{isToolNode ? `${selectedTool?.source ?? (workflowManaged ? "workflow-scoped" : "tool")} · ${selectedTool?.output_type ?? node.tool_name ?? "output"}` : selectedAgent?.id ?? node.agent_id ?? "Selecione um agente salvo."}</small>
                        </div>
                        <div className="workflow-node__controls">
                          <button type="button" onClick={() => moveWorkflowNode(index, -1)} disabled={workflowManaged || index === 0} aria-label="Move node up">↑</button>
                          <button type="button" onClick={() => moveWorkflowNode(index, 1)} disabled={workflowManaged || index === workflowNodes.length - 1} aria-label="Move node down">↓</button>
                          <button type="button" onClick={() => removeWorkflowNode(node.id)} disabled={workflowManaged} aria-label="Remove node">×</button>
                        </div>
                      </div>
                      {index < workflowNodes.length - 1 && <div className="workflow-connector"><span>artifact</span><div /></div>}
                    </div>
                  );
                })}
                <div className="workflow-add-actions">
                  <button type="button" className="workflow-add-node" onClick={addWorkflowNode} disabled={workflowManaged || !agents.length}><Plus size={16} /> Add agent node</button>
                  <button type="button" className="workflow-add-node workflow-add-node--tool" onClick={addWorkflowToolNode} disabled={workflowManaged || !tools.length}><Wand2 size={16} /> Add tool node</button>
                </div>
              </div>

              <form className="workflow-input" onSubmit={runWorkflow}>
                {workflowId === "maintenance-service-extractor" ? (
                  <div className="workflow-source">
                    <div className="workflow-source__heading">
                      <div><div className="eyebrow">Entrada da extração</div><h3>Conteúdo da manutenção</h3></div>
                      <label className="file-picker">
                        <Upload size={16} />
                        <span>{maintenanceSourceFile || "Carregar .md ou .txt"}</span>
                        <input type="file" accept=".md,.txt,text/markdown,text/plain" onChange={loadMaintenanceSourceFile} />
                      </label>
                    </div>
                    <p className="muted">Cole aqui o texto da ordem de serviço ou orçamento; também pode carregar um arquivo Markdown ou texto. A extração retorna os dados estruturados para você revisar e integrar.</p>
                    <div className="field-group field-group--full">
                      <label htmlFor="maintenance-source">Texto ou Markdown</label>
                      <textarea
                        id="maintenance-source"
                        value={maintenanceSourceText}
                        onChange={(event) => {
                          setMaintenanceSourceText(event.target.value);
                          setMaintenanceSourceFile("");
                        }}
                        rows={12}
                        placeholder={"Cole aqui o conteúdo do arquivo .md de exemplo..."}
                      />
                    </div>
                  </div>
                ) : (
                  <div className="field-group field-group--full">
                    <label>Entrada do workflow (JSON)</label>
                    <textarea value={workflowInput} onChange={(event) => setWorkflowInput(event.target.value)} rows={6} placeholder={'{"input":"..."}'} />
                  </div>
                )}
                <div className="workflow-actions">
                  <span>{workflowId === "maintenance-service-extractor" ? "O texto será extraído e validado antes de ser apresentado em JSON." : "Informe um objeto JSON compatível com o contrato de entrada, se definido."}</span>
                  <button type="submit" className="composer-button" disabled={workflowLoading || !workflowNodes.length}>
                    {workflowLoading ? <LoaderCircle className="spin" size={17} /> : <Play size={17} />}
                    {workflowLoading ? "Executando workflow" : "Executar workflow"}
                  </button>
                </div>
              </form>

              {workflowError && <div className="error-message"><CircleAlert size={16} /> {workflowError}</div>}

              {workflowResponse ? (
                <div className="workflow-result">
                  <div className="workflow-result__heading">
                    <div><div className="eyebrow">Latest workflow run</div><h3>Resultado da execução</h3></div>
                    <span className="trace-status"><Check size={15} /> {workflowResponse.run.status}</span>
                  </div>
                  <div className="workflow-metrics">
                    <div><span>Nós</span><strong>{workflowResponse.run.node_runs.length}</strong></div>
                    <div><span>Tokens</span><strong>{workflowResponse.run.total_tokens}</strong></div>
                    <div><span>Custo</span><strong>{workflowResponse.run.estimated_cost === null ? "N/D" : `${workflowResponse.run.cost_currency ?? "USD"} ${workflowResponse.run.estimated_cost.toFixed(2)}`}</strong></div>
                    <div><span>Duração</span><strong>{formatDuration(workflowResponse.run.duration_ms)}</strong></div>
                  </div>
                  <div className="workflow-node-runs">
                    {workflowResponse.run.node_runs.map((nodeRun, index) => (
                      <div className="workflow-node-run" key={nodeRun.node_id}>
                        <span className="trace-index">0{index + 1}</span>
                        <div><strong>{nodeRun.kind === "tool" ? nodeRun.tool_name ?? "Tool" : agents.find((agent) => agent.id === workflowNodes[index]?.agent_id)?.name ?? nodeRun.node_id}</strong><small>{nodeRun.status} · {nodeRun.total_tokens} tokens · {formatDuration(nodeRun.duration_ms)}</small></div>
                        <Check size={15} />
                      </div>
                    ))}
                  </div>
                  <div className="workflow-artifact">
                    <div className="workflow-artifact__header"><FileOutput size={16} /><strong>Artefato final</strong><span>{workflowResponse.output.type}</span></div>
                    <div className="answer-content">{typeof workflowResponse.output.content === "string" ? <ReactMarkdown remarkPlugins={[remarkGfm]}>{workflowResponse.output.content}</ReactMarkdown> : <pre>{JSON.stringify(workflowResponse.output.content, null, 2)}</pre>}</div>
                  </div>
                </div>
              ) : (
                <div className="inspector-empty workflow-empty"><Workflow size={28} /><p>Execute o fluxo para ver os artefatos, métricas e traces de cada agente.</p></div>
              )}
            </div>
          )}

          {activeSection === "definition" && (
            <div className="definition-panel definition-panel--section">
              <div className="panel-heading">
                <div>
                  <div className="eyebrow">Definition</div>
                  <h2>Agent config</h2>
                </div>
                <Wand2 size={18} />
              </div>
              <pre>{JSON.stringify(generatedAgent, null, 2)}</pre>
            </div>
          )}

          {activeSection === "memory" && (
            <div className="definition-panel definition-panel--section">
              <div className="panel-heading">
                <div>
                  <div className="eyebrow">Memory</div>
                  <h2>Thread context</h2>
                </div>
                <Database size={18} />
              </div>
              {response ? (
                <div className="memory-detail">
                  <p>Context recalled during the latest sandbox run.</p>
                  {response.memories_used.length ? (
                    <ul>{response.memories_used.map((memory, index) => <li key={`${memory}-${index}`}>{memory}</li>)}</ul>
                  ) : (
                    <div className="inspector-empty">No previous context in this thread.</div>
                  )}
                </div>
              ) : (
                <div className="inspector-empty">Run the sandbox to populate thread memory.</div>
              )}
            </div>
          )}

          {activeSection === "trace" && (
            <div className="definition-panel definition-panel--section trace-panel">
              <div className="panel-heading">
                <div>
                  <div className="eyebrow">Persisted observability</div>
                  <h2>Agent runs</h2>
                </div>
                <button
                  type="button"
                  className="run-refresh"
                  onClick={() => setRunsRefreshKey((current) => current + 1)}
                  disabled={runsLoading}
                  aria-label="Atualizar execuções"
                >
                  {runsLoading ? <LoaderCircle className="spin" size={16} /> : <RefreshCw size={16} />}
                  Atualizar
                </button>
              </div>
              <p className="run-history-caption">Execuções persistidas mais recentes. Selecione um run para inspecionar métricas e etapas.</p>
              {runsError && <div className="error-message"><CircleAlert size={16} /> {runsError}</div>}
              <div className="runs-table-wrap">
                <table className="runs-table">
                  <thead>
                    <tr>
                      <th>Início</th>
                      <th>Agente / workflow</th>
                      <th>Modelo</th>
                      <th>Status</th>
                      <th>Tokens</th>
                      <th>Custo estimado</th>
                      <th>Duração</th>
                    </tr>
                  </thead>
                  <tbody>
                    {persistedRuns.map((run) => (
                      <tr key={run.id} className={selectedRunId === run.id ? "is-selected" : ""}>
                        <td>{formatTimestamp(run.started_at)}</td>
                        <td>
                          <button
                            type="button"
                            className="run-select"
                            onClick={() => setSelectedRunId(run.id)}
                            aria-pressed={selectedRunId === run.id}
                          >
                            {run.agent_id ?? run.workflow_id ?? run.kind}
                          </button>
                          <small>{run.kind} · {run.id.slice(0, 8)}</small>
                        </td>
                        <td>{run.model_name ?? "—"}</td>
                        <td><span className={`run-status run-status--${run.status}`}>{run.status}</span></td>
                        <td>{run.total_tokens.toLocaleString("pt-BR")}</td>
                        <td>{formatCost(run.estimated_cost, run.cost_currency)}</td>
                        <td>{run.duration_ms === null ? "—" : formatDuration(run.duration_ms)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {runsLoading && <div className="runs-message"><LoaderCircle className="spin" size={17} /> Carregando execuções…</div>}
                {!runsLoading && !runsError && persistedRuns.length === 0 && (
                  <div className="runs-message">Nenhuma execução persistida. Execute um agente ou workflow com o banco configurado.</div>
                )}
              </div>

              {selectedRunId && (
                <section className="run-detail" aria-label="Detalhes da execução selecionada">
                  <div className="run-history-heading">
                    <div>
                      <div className="eyebrow">Run detail</div>
                      <h3>{selectedRun?.run.agent_id ?? selectedRun?.run.workflow_id ?? "Execução selecionada"}</h3>
                    </div>
                    {runDetailLoading && <LoaderCircle className="spin" size={17} />}
                  </div>
                  {runDetailError && <div className="error-message"><CircleAlert size={16} /> {runDetailError}</div>}
                  {selectedRun && (
                    <>
                      <div className="trace-summary-grid">
                        <div><span>Status</span><strong>{selectedRun.run.status}</strong></div>
                        <div><span>Modelo</span><strong>{selectedRun.run.model_name ?? "—"}</strong></div>
                        <div><span>Total tokens</span><strong>{selectedRun.run.total_tokens.toLocaleString("pt-BR")}</strong></div>
                        <div><span>Entrada / saída</span><strong>{selectedRun.run.input_tokens} / {selectedRun.run.output_tokens}</strong></div>
                        <div><span>Custo estimado</span><strong>{formatCost(selectedRun.run.estimated_cost, selectedRun.run.cost_currency)}</strong></div>
                      </div>
                      <div className="trace-identifiers">
                        <div><span>Run ID</span><code>{selectedRun.run.id}</code></div>
                        {selectedRun.run.trace_id && <div><span>Trace ID</span><code>{selectedRun.run.trace_id}</code></div>}
                        {selectedRun.run.parent_run_id && <div><span>Parent run</span><code>{selectedRun.run.parent_run_id}</code></div>}
                        {selectedRun.run.error_code && <div><span>Erro</span><code>{selectedRun.run.error_code}</code></div>}
                      </div>
                      {selectedRun.generations.length > 0 && (
                        <div className="run-detail-section">
                          <h4>Generations</h4>
                          <div className="run-detail-list">
                            {selectedRun.generations.map((generation) => (
                              <div className="run-detail-item" key={generation.id}>
                                <div>
                                  <strong>{generation.model_name}</strong>
                                  <span>{generation.provider ?? "provider N/D"} · {generation.input_tokens} entrada / {generation.output_tokens} saída · {generation.latency_ms === null ? "latência N/D" : formatDuration(generation.latency_ms)}</span>
                                </div>
                                <b>{formatCost(generation.estimated_cost, generation.cost_currency)}</b>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                      {selectedRun.steps.length > 0 && (
                        <div className="run-detail-section">
                          <h4>Etapas</h4>
                          <div className="run-detail-list">
                            {selectedRun.steps.map((step) => (
                              <div className="run-detail-item" key={step.id}>
                                <div><strong>{step.name}</strong><span>{step.kind} · {step.status}</span></div>
                                <b>{step.duration_ms === null ? "—" : formatDuration(step.duration_ms)}</b>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                      {selectedRun.nodes.length > 0 && (
                        <div className="run-detail-section">
                          <h4>Nós do workflow</h4>
                          <div className="run-detail-list">
                            {selectedRun.nodes.map((node) => (
                              <div className="run-detail-item" key={node.node_id}>
                                <div>
                                  <strong>{node.node_id}</strong>
                                  <span>{node.kind === "tool" ? node.tool_name : node.model_name} · {node.status} · {node.total_tokens} tokens</span>
                                </div>
                                <b>{formatCost(node.estimated_cost, node.cost_currency)}</b>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </>
                  )}
                  {!runDetailLoading && !runDetailError && !selectedRun && (
                    <div className="runs-message">Não foi possível encontrar os detalhes deste run.</div>
                  )}
                </section>
              )}
            </div>
          )}

          {activeSection === "agents" && (
            <div className="definition-panel definition-panel--section">
              <div className="panel-heading">
                <div>
                  <div className="eyebrow">Agents</div>
                  <h2>Choose an agent</h2>
                </div>
                <Bot size={18} />
              </div>
              <div className="agent-list agent-list--main">
                <div className="agent-list-heading">
                  <div className="eyebrow">Available agents</div>
                  <button type="button" className="agent-list-add" onClick={createAgent} title="Create agent">
                    <Plus size={14} />
                    <span>New agent</span>
                  </button>
                </div>
                <label className="catalog-search">
                  <Search size={15} aria-hidden="true" />
                  <input
                    type="search"
                    value={agentSearch}
                    onChange={(event) => setAgentSearch(event.target.value)}
                    placeholder="Pesquisar agente por nome"
                    aria-label="Pesquisar agentes por nome"
                  />
                </label>
                {filteredAgents.length ? filteredAgents.map((agent) => (
                  <div className={`agent-list-item ${selectedAgentId === agent.id ? "active" : ""}`} key={agent.id}>
                    <button type="button" className="agent-list-select" onClick={() => loadAgent(agent.id)} disabled={agent.managed}>
                      <span>{agent.name}</span>
                      <small>{agent.managed ? `Managed · workflow · ${agent.id}` : `v${agent.version} · ${agent.id}`}</small>
                    </button>
                    {!agent.managed && (
                      <button type="button" className="agent-list-delete" onClick={() => deleteAgent(agent)} title={`Delete ${agent.name}`} aria-label={`Delete ${agent.name}`}>
                        <Trash2 size={15} />
                      </button>
                    )}
                  </div>
                )) : <p className="agent-list-empty">{agents.length ? "Nenhum agente encontrado." : "No agents available yet."}</p>}
              </div>
            </div>
          )}
        </section>

        {activeSection !== "home" && <aside className="inspector">
          {activeSection === "workflow" ? (
            <div className="workflow-inspector">
              <div className="inspector-heading">
                <div><div className="eyebrow">Workflow inspector</div><h2>Run overview</h2></div>
                <Workflow size={18} />
              </div>
              <div className="sandbox-rules">
                <div className="mini-stat"><GitBranch size={14} /> {workflowName}</div>
                {workflowNodes.map((node, index) => (
                  <div className="mini-stat" key={node.id}>
                    {String(index + 1).padStart(2, "0")} · {workflowNodeName(node)} · {node.kind === "tool" ? "tool" : "agent"}
                  </div>
                ))}
              </div>
              {workflowFailure ? (
                <div className="trace-identifiers workflow-identifiers workflow-failure">
                  <div><span>Execution</span><code>{typeof workflowFailure.status === "number" ? `HTTP ${workflowFailure.status}` : workflowFailure.status} · {workflowFailure.code ?? "failed"}</code></div>
                  <div><span>Reason</span><code>{workflowFailure.message}</code></div>
                  {workflowFailure.failed_node && <div><span>Failed node</span><code>{workflowFailure.failed_node}</code></div>}
                  {(workflowFailure.provider || workflowFailure.model_name) && <div><span>Provider / model</span><code>{[workflowFailure.provider, workflowFailure.model_name].filter(Boolean).join(" · ")}</code></div>}
                  {workflowFailure.timeout_seconds !== undefined && <div><span>Timeout</span><code>{workflowFailure.timeout_seconds}s</code></div>}
                  {workflowFailure.run_id && <div><span>Workflow run</span><code>{workflowFailure.run_id}</code></div>}
                  {workflowFailure.trace_id && <div><span>Parent trace</span><code>{workflowFailure.trace_id}</code></div>}
                </div>
              ) : workflowResponse ? (
                <div className="trace-identifiers workflow-identifiers">
                  <div><span>Workflow run</span><code>{workflowResponse.run.id}</code></div>
                  <div><span>Parent trace</span><code>{workflowResponse.run.trace_id}</code></div>
                  <div><span>Models</span><code>{workflowResponse.run.models_used.join(" · ") || "No model call recorded"}</code></div>
                </div>
              ) : <div className="inspector-empty"><Workflow size={28} /><p>Execute o fluxo para ver o status, os IDs de run/trace e os detalhes de falha.</p></div>}
            </div>
          ) : (
          <>
          <div className="inspector-heading">
            <div>
              <div className="eyebrow">Run inspector</div>
              <h2>Sandbox</h2>
            </div>
            <MessageSquareText size={18} />
          </div>

          <div className="sandbox-rules">
            <div className="mini-stat"><BrainCircuit size={14} /> Plan/act/reflect</div>
            <div className="mini-stat"><Shield size={14} /> Guardrails enabled</div>
            <div className="mini-stat"><Database size={14} /> {retrievalEnabled ? "RAG on" : "RAG off"}</div>
          </div>

          <div className="chat-surface chat-surface--compact">
            {response ? (
              <div className="answer">
                <div className="message-label">
                  <span className="avatar small"><img src={agentIcon} alt="" /></span>
                  {agentName}
                  <time>just now</time>
                </div>
                <div className="answer-content">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{response.answer}</ReactMarkdown>
                </div>
              </div>
            ) : (
              <div className="empty-state">
                <span>01</span>
                <p>Run the sandbox to see the agent output and trace.</p>
              </div>
            )}

            {error && (
              <div className="error-message"><CircleAlert size={16} /> {error}</div>
            )}

            <form className="composer" onSubmit={runAgent}>
              <textarea value={message} onChange={(event) => setMessage(event.target.value)} aria-label="Message" rows={4} />
              <button type="submit" disabled={loading} title="Run agent">
                {loading ? <LoaderCircle className="spin" size={18} /> : <Send size={18} />}
                <span>{loading ? "Running" : "Run agent"}</span>
              </button>
            </form>
          </div>

          {response ? (
            <>
              <div className="trace-status"><Check size={15} /> {response.status}</div>
              <div className="trace-list">
                {response.steps.map((step, index) => (
                  <div className="trace-step" key={`${step.name}-${index}`}>
                    <span className="trace-index">0{index + 1}</span>
                    <div>
                      <strong>{step.name}</strong>
                      <p>{step.detail}</p>
                    </div>
                    <Check size={14} />
                  </div>
                ))}
              </div>
              <div className="memory-box">
                <div>
                  <Database size={15} />
                  <strong>Memory used</strong>
                </div>
                <p>{response.memories_used.length ? response.memories_used.join(" · ") : "No previous context in this thread."}</p>
              </div>
            </>
          ) : (
            <div className="inspector-empty">
              <Bot size={28} />
              <p>Execute a prompt to inspect memory, routing and reflection decisions.</p>
            </div>
          )}
          </>
          )}
        </aside>}
      </section>

    </main>
  );
}
