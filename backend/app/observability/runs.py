from collections.abc import Sequence
from datetime import datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app.models.agent import AgentDefinition, RunRequest, RunResponse
from app.models.workflow import NodeRun, WorkflowDefinition, WorkflowRun


class RunStore:
    """Persists product-level run summaries without replacing Langfuse traces."""

    def __init__(self, database_url: str | None = None) -> None:
        self._connection = psycopg.connect(database_url, autocommit=True) if database_url else None

    def setup(self) -> None:
        if not self._connection:
            return
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    id uuid PRIMARY KEY,
                    kind text NOT NULL,
                    agent_id text,
                    workflow_id text,
                    parent_run_id uuid,
                    parent_trace_id text,
                    workflow_version integer,
                    thread_id text NOT NULL,
                    user_id text,
                    tenant_id uuid,
                    status text NOT NULL,
                    model_name text,
                    input jsonb NOT NULL DEFAULT '{}'::jsonb,
                    output jsonb,
                    input_tokens integer NOT NULL DEFAULT 0,
                    output_tokens integer NOT NULL DEFAULT 0,
                    total_tokens integer NOT NULL DEFAULT 0,
                    estimated_cost numeric,
                    cost_currency text,
                    duration_ms integer,
                    trace_id text,
                    error_code text,
                    error_message text,
                    started_at timestamptz NOT NULL,
                    finished_at timestamptz,
                    created_at timestamptz NOT NULL DEFAULT now()
                );

                CREATE TABLE IF NOT EXISTS run_generations (
                    id bigserial PRIMARY KEY,
                    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    node_id text,
                    agent_id text,
                    model_name text NOT NULL,
                    input_tokens integer NOT NULL DEFAULT 0,
                    output_tokens integer NOT NULL DEFAULT 0,
                    total_tokens integer NOT NULL DEFAULT 0,
                    estimated_cost numeric,
                    cost_currency text,
                    latency_ms integer,
                    provider text,
                    created_at timestamptz NOT NULL DEFAULT now()
                );

                CREATE TABLE IF NOT EXISTS run_steps (
                    id bigserial PRIMARY KEY,
                    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    node_id text,
                    kind text NOT NULL,
                    name text NOT NULL,
                    status text NOT NULL,
                    duration_ms integer,
                    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
                    started_at timestamptz,
                    finished_at timestamptz
                );

                CREATE TABLE IF NOT EXISTS workflow_node_runs (
                    workflow_run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    node_id text NOT NULL,
                    kind text NOT NULL DEFAULT 'agent',
                    agent_run_id uuid REFERENCES runs(id) ON DELETE CASCADE,
                    tool_name text,
                    status text NOT NULL,
                    model_name text,
                    input_tokens integer NOT NULL DEFAULT 0,
                    output_tokens integer NOT NULL DEFAULT 0,
                    total_tokens integer NOT NULL DEFAULT 0,
                    estimated_cost numeric,
                    cost_currency text,
                    duration_ms integer,
                    trace_id text NOT NULL,
                    input_artifact_ids text[] NOT NULL DEFAULT '{}',
                    output_artifact_ids text[] NOT NULL DEFAULT '{}',
                    created_at timestamptz NOT NULL DEFAULT now(),
                    PRIMARY KEY (workflow_run_id, node_id)
                );

                ALTER TABLE runs ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'agent';
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS workflow_id text;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS parent_run_id uuid;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS parent_trace_id text;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS workflow_version integer;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS model_name text;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS input_tokens integer NOT NULL DEFAULT 0;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS output_tokens integer NOT NULL DEFAULT 0;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS total_tokens integer NOT NULL DEFAULT 0;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS estimated_cost numeric NOT NULL DEFAULT 0;
                ALTER TABLE runs ALTER COLUMN estimated_cost DROP NOT NULL;
                ALTER TABLE runs ALTER COLUMN estimated_cost DROP DEFAULT;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS cost_currency text;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS duration_ms integer;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS error_code text;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS error_message text;
                ALTER TABLE runs ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
                ALTER TABLE workflow_node_runs ALTER COLUMN agent_run_id DROP NOT NULL;
                ALTER TABLE workflow_node_runs ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'agent';
                ALTER TABLE workflow_node_runs ADD COLUMN IF NOT EXISTS tool_name text;
                ALTER TABLE workflow_node_runs ALTER COLUMN estimated_cost DROP NOT NULL;
                ALTER TABLE workflow_node_runs ALTER COLUMN estimated_cost DROP DEFAULT;
                ALTER TABLE workflow_node_runs ADD COLUMN IF NOT EXISTS cost_currency text;
                ALTER TABLE run_generations ALTER COLUMN estimated_cost DROP NOT NULL;
                ALTER TABLE run_generations ALTER COLUMN estimated_cost DROP DEFAULT;
                ALTER TABLE run_generations ADD COLUMN IF NOT EXISTS cost_currency text;

                CREATE INDEX IF NOT EXISTS runs_agent_started_idx ON runs (agent_id, started_at DESC);
                CREATE INDEX IF NOT EXISTS runs_status_started_idx ON runs (status, started_at DESC);
                CREATE INDEX IF NOT EXISTS runs_workflow_idx ON runs (workflow_id, started_at DESC);
                CREATE INDEX IF NOT EXISTS run_generations_run_idx ON run_generations (run_id);
                CREATE INDEX IF NOT EXISTS run_steps_run_idx ON run_steps (run_id);
                CREATE INDEX IF NOT EXISTS workflow_node_runs_agent_idx ON workflow_node_runs (agent_run_id);

                ALTER TABLE runs ALTER COLUMN tenant_id DROP NOT NULL;
                ALTER TABLE runs ALTER COLUMN input SET DEFAULT '{}'::jsonb;
                """
            )

    def list_runs(
        self,
        *,
        limit: int = 50,
        kind: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        if not self._connection:
            return []

        conditions: list[str] = []
        params: list[Any] = []
        if kind:
            conditions.append("kind = %s")
            params.append(kind)
        if status:
            conditions.append("status = %s")
            params.append(status)
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.append(limit)

        with self._connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT id::text, kind, agent_id, workflow_id, status, model_name,
                    input_tokens, output_tokens, total_tokens,
                    estimated_cost::double precision, cost_currency, duration_ms,
                    trace_id, error_code, started_at, finished_at
                FROM runs
                {where_clause}
                ORDER BY started_at DESC, id DESC
                LIMIT %s
                """,
                tuple(params),
            )
            return self._rows_as_dicts(cursor)

    def count_runs(self) -> int | None:
        if not self._connection:
            return None
        with self._connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM runs")
            return int(cursor.fetchone()[0])

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        if not self._connection:
            return None

        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id::text, kind, agent_id, workflow_id, parent_run_id::text,
                    parent_trace_id, workflow_version, thread_id, status, model_name,
                    input_tokens, output_tokens, total_tokens,
                    estimated_cost::double precision, cost_currency, duration_ms,
                    trace_id, error_code, started_at, finished_at
                FROM runs
                WHERE id = %s::uuid
                """,
                (run_id,),
            )
            run_rows = self._rows_as_dicts(cursor)
            if not run_rows:
                return None

            cursor.execute(
                """
                SELECT id, node_id, agent_id, model_name, input_tokens, output_tokens,
                    total_tokens, estimated_cost::double precision, cost_currency,
                    latency_ms, provider, created_at
                FROM run_generations
                WHERE run_id = %s::uuid
                ORDER BY id
                """,
                (run_id,),
            )
            generations = self._rows_as_dicts(cursor)

            cursor.execute(
                """
                SELECT id, node_id, kind, name, status, duration_ms, started_at, finished_at
                FROM run_steps
                WHERE run_id = %s::uuid
                ORDER BY id
                """,
                (run_id,),
            )
            steps = self._rows_as_dicts(cursor)

            cursor.execute(
                """
                SELECT node_id, kind, agent_run_id::text, tool_name, status, model_name,
                    input_tokens, output_tokens, total_tokens,
                    estimated_cost::double precision, cost_currency, duration_ms, trace_id
                FROM workflow_node_runs
                WHERE workflow_run_id = %s::uuid
                ORDER BY created_at, node_id
                """,
                (run_id,),
            )
            nodes = self._rows_as_dicts(cursor)
            return {
                "run": run_rows[0],
                "generations": generations,
                "steps": steps,
                "nodes": nodes,
            }

    @staticmethod
    def _rows_as_dicts(cursor: Any) -> list[dict[str, Any]]:
        columns = [column.name for column in cursor.description]
        rows: list[dict[str, Any]] = []
        for values in cursor.fetchall():
            row = dict(zip(columns, values))
            for key, value in row.items():
                if isinstance(value, datetime):
                    row[key] = value.isoformat()
            rows.append(row)
        return rows

    def start(self, agent: AgentDefinition, request: RunRequest, run_id: str, trace_id: str) -> None:
        if not self._connection:
            return
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO runs (
                    id, kind, agent_id, workflow_id, parent_run_id, parent_trace_id, thread_id, user_id, status, model_name, trace_id, started_at
                )
                VALUES (%s::uuid, 'agent', %s, %s, %s::uuid, %s, %s, %s, 'running', %s, %s, now())
                """,
                (
                    run_id,
                    agent.id,
                    request.metadata.get("workflow_id"),
                    request.metadata.get("parent_run_id"),
                    request.metadata.get("parent_trace_id"),
                    request.thread_id,
                    request.user_id,
                    agent.model,
                    trace_id,
                ),
            )

    def start_workflow(
        self,
        workflow: WorkflowDefinition,
        workflow_run: WorkflowRun,
        user_id: str,
        persisted_input: dict[str, Any] | None = None,
    ) -> None:
        if not self._connection:
            return
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO runs (
                    id, kind, workflow_id, workflow_version, thread_id, user_id, status, input, trace_id, started_at
                )
                VALUES (%s::uuid, 'workflow', %s, %s, %s, %s, 'running', %s, %s, now())
                """,
                (
                    workflow_run.id,
                    workflow.id,
                    workflow.version,
                    workflow_run.id,
                    user_id,
                    Jsonb(persisted_input if persisted_input is not None else workflow_run.input),
                    workflow_run.trace_id,
                ),
            )

    def start_maintenance_extraction(
        self,
        run_id: str,
        trace_id: str,
        input_metadata: dict[str, Any],
    ) -> None:
        if not self._connection:
            return
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO runs (id, kind, thread_id, status, input, trace_id, started_at)
                VALUES (%s::uuid, 'maintenance_extraction', %s, 'running', %s, %s, now())
                """,
                (run_id, run_id, Jsonb(input_metadata), trace_id),
            )

    def finish_maintenance_extraction(
        self,
        run_id: str,
        response: dict[str, Any],
        duration_ms: float,
        step_metadata: dict[str, Any],
    ) -> None:
        if not self._connection:
            return
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE runs
                SET status = 'completed', output = %s, duration_ms = %s, finished_at = now()
                WHERE id = %s::uuid
                """,
                (Jsonb(response), round(duration_ms), run_id),
            )
            cursor.execute(
                """
                INSERT INTO run_steps (run_id, kind, name, status, duration_ms, metadata, started_at, finished_at)
                VALUES (%s::uuid, 'transform', 'maintenance_extraction', 'completed', %s, %s, now(), now())
                """,
                (run_id, round(duration_ms), Jsonb(step_metadata)),
            )

    def fail_maintenance_extraction(
        self,
        run_id: str,
        error: Exception,
        duration_ms: float,
    ) -> None:
        if not self._connection:
            return
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE runs
                SET status = 'failed', error_code = %s, error_message = %s,
                    duration_ms = %s, finished_at = now()
                WHERE id = %s::uuid
                """,
                (type(error).__name__, str(error)[:1000], round(duration_ms), run_id),
            )

    def finish_workflow(self, workflow_run: WorkflowRun, output: Any) -> None:
        if not self._connection:
            return
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE runs
                SET status = %s, output = %s, input_tokens = %s, output_tokens = %s,
                    total_tokens = %s, estimated_cost = %s, cost_currency = %s,
                    duration_ms = %s, finished_at = now()
                WHERE id = %s::uuid
                """,
                (
                    workflow_run.status,
                    Jsonb(output),
                    workflow_run.input_tokens,
                    workflow_run.output_tokens,
                    workflow_run.total_tokens,
                    workflow_run.estimated_cost,
                    workflow_run.cost_currency,
                    round(workflow_run.duration_ms),
                    workflow_run.id,
                ),
            )
            for node_run in workflow_run.node_runs:
                self._insert_node_run(cursor, node_run)

    def fail_workflow(self, workflow_run: WorkflowRun) -> None:
        if not self._connection:
            return
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE runs
                SET status = 'failed', error_message = %s, duration_ms = %s, finished_at = now()
                WHERE id = %s::uuid
                """,
                (workflow_run.error, round(workflow_run.duration_ms), workflow_run.id),
            )
            for node_run in workflow_run.node_runs:
                self._insert_node_run(cursor, node_run)

    @staticmethod
    def _insert_node_run(cursor: Any, node_run: NodeRun) -> None:
        cursor.execute(
            """
            INSERT INTO workflow_node_runs (
                workflow_run_id, node_id, kind, agent_run_id, tool_name, status, model_name,
                input_tokens, output_tokens, total_tokens, estimated_cost, cost_currency,
                duration_ms, trace_id, input_artifact_ids, output_artifact_ids
            )
            VALUES (%s::uuid, %s, %s, %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (workflow_run_id, node_id) DO UPDATE SET
                kind = EXCLUDED.kind,
                agent_run_id = EXCLUDED.agent_run_id,
                tool_name = EXCLUDED.tool_name,
                status = EXCLUDED.status,
                model_name = EXCLUDED.model_name,
                input_tokens = EXCLUDED.input_tokens,
                output_tokens = EXCLUDED.output_tokens,
                total_tokens = EXCLUDED.total_tokens,
                estimated_cost = EXCLUDED.estimated_cost,
                cost_currency = EXCLUDED.cost_currency,
                duration_ms = EXCLUDED.duration_ms,
                trace_id = EXCLUDED.trace_id,
                input_artifact_ids = EXCLUDED.input_artifact_ids,
                output_artifact_ids = EXCLUDED.output_artifact_ids
            """,
            (
                node_run.workflow_run_id,
                node_run.node_id,
                node_run.kind,
                node_run.agent_run_id,
                node_run.tool_name,
                node_run.status,
                node_run.model_name,
                node_run.input_tokens,
                node_run.output_tokens,
                node_run.total_tokens,
                node_run.estimated_cost,
                node_run.cost_currency,
                round(node_run.duration_ms),
                node_run.trace_id,
                node_run.input_artifact_ids,
                node_run.output_artifact_ids,
            ),
        )

    def finish(
        self,
        response: RunResponse,
        agent: AgentDefinition,
        duration_ms: float,
        steps: Sequence[dict[str, Any]],
    ) -> None:
        if not self._connection:
            return
        finished_at = datetime.now().astimezone()
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE runs
                SET status = %s,
                    model_name = %s,
                    input_tokens = %s,
                    output_tokens = %s,
                    total_tokens = %s,
                    estimated_cost = %s,
                    cost_currency = %s,
                    duration_ms = %s,
                    finished_at = %s
                WHERE id = %s
                """,
                (
                    response.status,
                    response.model_name or agent.model,
                    response.input_tokens,
                    response.output_tokens,
                    response.total_tokens,
                    response.estimated_cost,
                    response.cost_currency,
                    round(duration_ms),
                    finished_at,
                    response.run_id,
                ),
            )
            cursor.execute(
                """
                INSERT INTO run_generations (
                    run_id, agent_id, model_name, input_tokens, output_tokens, total_tokens,
                    estimated_cost, cost_currency, latency_ms, provider
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    response.run_id,
                    agent.id,
                    response.model_name or agent.model,
                    response.input_tokens,
                    response.output_tokens,
                    response.total_tokens,
                    response.estimated_cost,
                    response.cost_currency,
                    round(duration_ms),
                    (response.model_name or agent.model).split(":", 1)[0],
                ),
            )
            for step in steps:
                cursor.execute(
                    """
                    INSERT INTO run_steps (run_id, kind, name, status, metadata)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (response.run_id, self._step_kind(step["name"]), step["name"], response.status, Jsonb(step)),
                )

    def fail(self, run_id: str, error: Exception, duration_ms: float) -> None:
        if not self._connection:
            return
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE runs
                SET status = 'failed',
                    error_code = %s,
                    error_message = %s,
                    duration_ms = %s,
                    finished_at = now()
                WHERE id = %s
                """,
                (type(error).__name__, str(error)[:1000], round(duration_ms), run_id),
            )

    def close(self) -> None:
        if self._connection:
            self._connection.close()

    @staticmethod
    def _step_kind(name: str) -> str:
        if name in {"memory", "retrieval", "tool", "act", "guardrail", "confirmation"}:
            return "tool" if name == "act" else name
        if name in {"plan", "reflect"}:
            return "generation"
        return "transform"
