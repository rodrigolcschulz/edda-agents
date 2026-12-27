from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import tempfile
from typing import Any, AsyncIterator

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware

from app.agents.store import AgentDraftStore
from app.artifacts.store import ArtifactStore
from app.graph.checkpoint import PostgresCheckpointer
from app.graph.hello import OpenAIModel, OllamaModel, deterministic_model
from app.graph.runtime import AgentRuntime
from app.graph.workflow import WorkflowRuntime
from app.memory.store import InMemoryStore
from app.models.artifact import ArtifactUploadResponse, TextArtifactRequest
from app.models.agent import AgentDefinition, DraftResponse, DraftSummary, RunRequest, RunResponse, ToolDescriptor
from app.models.workflow import WorkflowExecutionRequest, WorkflowRunResponse
from app.observability.langfuse import LangfuseClient
from app.observability.runs import RunStore
from app.tools.registry import ToolRegistry
from app.tools.sandbox import SandboxedTool
from app.tools.transcription import FasterWhisperTranscriptionTool
from app.models.workflow import WorkflowDefinition, WorkflowDraftResponse, WorkflowSummary
from app.workflows.store import WorkflowDefinitionStore

checkpointer: PostgresCheckpointer | None = None
draft_store: AgentDraftStore | None = None
run_store: RunStore | None = None
workflow_store: WorkflowDefinitionStore | None = None
artifact_store: ArtifactStore | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global checkpointer, draft_store, run_store, workflow_store, artifact_store
    database_url = os.getenv("DATABASE_URL")
    draft_store = AgentDraftStore(database_url)
    draft_store.setup()
    run_store = RunStore(database_url)
    run_store.setup()
    workflow_store = WorkflowDefinitionStore(database_url)
    workflow_store.setup()
    artifact_endpoint = os.getenv("ARTIFACT_S3_ENDPOINT")
    if artifact_endpoint:
        artifact_store = ArtifactStore(
            database_url=database_url,
            endpoint_url=artifact_endpoint,
            access_key=os.getenv("ARTIFACT_S3_ACCESS_KEY"),
            secret_key=os.getenv("ARTIFACT_S3_SECRET_KEY"),
            bucket=os.getenv("ARTIFACT_S3_BUCKET", "edda-artifacts"),
            region=os.getenv("ARTIFACT_S3_REGION", "us-east-1"),
        )
        artifact_store.setup()
    runtime.set_run_store(run_store)
    if database_url:
        checkpointer = PostgresCheckpointer(database_url)
        checkpointer.setup()
        runtime.set_checkpointer(checkpointer.saver)
    yield
    if checkpointer:
        checkpointer.close()
        runtime.set_checkpointer(None)
        checkpointer = None
    if draft_store:
        draft_store.close()
        draft_store = None
    if run_store:
        run_store.close()
        run_store = None
        runtime.set_run_store(None)
    if workflow_store:
        workflow_store.close()
        workflow_store = None
    if artifact_store:
        artifact_store.close()
        artifact_store = None


app = FastAPI(title="AgentForge API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
tools = ToolRegistry()
tools.register_sandboxed(
    "echo",
    SandboxedTool(image="edda-agents-tool-runner", command=("python", "/runner/runner.py", "echo")),
    ToolDescriptor(
        name="echo",
        display_name="Echo",
        description="Runs a local test command in the tool sandbox.",
        source="sandbox",
        output_type="text",
    ),
)
tools.register(
    "transcribe",
    FasterWhisperTranscriptionTool(
        model_size=os.getenv("WHISPER_MODEL", "small"),
        device=os.getenv("WHISPER_DEVICE", "cpu"),
        compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "int8"),
    ),
    ToolDescriptor(
        name="transcribe",
        display_name="Audio transcription",
        description="Transcribes WAV, MP3, OGG, and Opus audio into a transcript artifact.",
        source="native",
        input_schema={
            "type": "object",
            "properties": {"audio_path": {"type": "string"}, "language": {"type": "string"}},
            "required": ["audio_path"],
        },
        output_type="transcript",
    ),
)
runtime = AgentRuntime(
    tools=tools,
    memory=InMemoryStore(),
    model=OllamaModel(),
    models={
        "local-deterministic": deterministic_model,
        "qwen3:14b": OllamaModel("qwen3:14b"),
        "gpt-4o-mini": OpenAIModel("gpt-4o-mini"),
    },
    tracer=LangfuseClient(),
)


def health() -> dict[str, str]:
    return {"status": "ok"}


app.get("/health")(health)


def run_agent(agent: AgentDefinition, request: RunRequest) -> RunResponse:
    return runtime.run(agent, request)


app.post("/v1/agents/run", response_model=RunResponse)(run_agent)

_AUDIO_TYPES = {
    ".wav": ({"audio/wav", "audio/x-wav", "audio/wave"}, "audio/wav"),
    ".mp3": ({"audio/mpeg", "audio/mp3"}, "audio/mpeg"),
    ".ogg": ({"audio/ogg", "application/ogg"}, "audio/ogg"),
    ".opus": ({"audio/opus", "audio/ogg", "application/ogg"}, "audio/opus"),
}
_IMAGE_TYPES = {
    ".png": ({"image/png"}, "image/png"),
    ".jpg": ({"image/jpeg", "image/jpg"}, "image/jpeg"),
    ".jpeg": ({"image/jpeg", "image/jpg"}, "image/jpeg"),
    ".webp": ({"image/webp"}, "image/webp"),
}
_UPLOAD_TYPES = {**_AUDIO_TYPES, **_IMAGE_TYPES}
_MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_MAX_TEXT_BYTES = 1024 * 1024


def _valid_upload_signature(suffix: str, header: bytes) -> bool:
    if suffix == ".wav":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE"
    if suffix == ".mp3":
        return header.startswith(b"ID3") or (
            len(header) >= 2 and header[0] == 0xFF and header[1] & 0xE0 == 0xE0
        )
    if suffix in {".ogg", ".opus"}:
        return header.startswith(b"OggS") and (suffix != ".opus" or b"OpusHead" in header)
    if suffix == ".png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if suffix in {".jpg", ".jpeg"}:
        return header.startswith(b"\xff\xd8\xff")
    if suffix == ".webp":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP"
    return False


@asynccontextmanager
async def _temporary_upload(
    upload: UploadFile,
    *,
    purpose: str,
    allowed_types: dict[str, tuple[set[str], str]],
    require_storage: bool,
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    temporary_path: str | None = None
    try:
        filename = upload.filename or ""
        suffix = Path(filename).suffix.lower()
        supported = allowed_types.get(suffix)
        content_type = upload.content_type.split(";", 1)[0].strip().lower() if upload.content_type else None
        if supported is None or (content_type and content_type not in supported[0]):
            raise HTTPException(status_code=415, detail="Unsupported upload type or file extension.")
        resolved_content_type = content_type or supported[1]

        total_bytes = 0
        header = bytearray()
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temporary_file:
            temporary_path = temporary_file.name
            while chunk := await upload.read(1024 * 1024):
                total_bytes += len(chunk)
                if total_bytes > _MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Uploaded file must not exceed 25 MiB.")
                if len(header) < 64:
                    header.extend(chunk[:64 - len(header)])
                temporary_file.write(chunk)

        if total_bytes == 0 or not _valid_upload_signature(suffix, bytes(header)):
            raise HTTPException(status_code=415, detail="Uploaded file content does not match its declared type.")
        if require_storage and artifact_store is None:
            raise HTTPException(status_code=503, detail="Artifact object storage is not configured.")

        record = None
        if artifact_store:
            record = artifact_store.store_file(
                temporary_path,
                filename,
                resolved_content_type,
                metadata={"purpose": purpose},
            )
        yield temporary_path, record
    finally:
        await upload.close()
        if temporary_path:
            Path(temporary_path).unlink(missing_ok=True)


def _upload_response(record: dict[str, Any]) -> ArtifactUploadResponse:
    return ArtifactUploadResponse(
        id=str(record["id"]),
        kind=str(record["kind"]),
        filename=record["filename"],
        content_type=str(record["content_type"]),
        size_bytes=int(record["size_bytes"]),
        sha256=str(record["sha256"]),
    )


async def upload_artifact(file: UploadFile = File(...)) -> ArtifactUploadResponse:
    try:
        async with _temporary_upload(
            file,
            purpose="workflow_input",
            allowed_types=_UPLOAD_TYPES,
            require_storage=True,
        ) as (_, record):
            if record is None:
                raise RuntimeError("Artifact storage did not return a record.")
            return _upload_response(record)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


app.post("/v1/artifacts", response_model=ArtifactUploadResponse)(upload_artifact)


def upload_text_artifact(request: TextArtifactRequest) -> ArtifactUploadResponse:
    if artifact_store is None:
        raise HTTPException(status_code=503, detail="Artifact object storage is not configured.")
    if len(request.text.encode("utf-8")) > _MAX_TEXT_BYTES:
        raise HTTPException(status_code=413, detail="Text input must not exceed 1 MiB.")
    try:
        return _upload_response(
            artifact_store.store_text(request.text, metadata={"purpose": "workflow_input"})
        )
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


app.post("/v1/artifacts/text", response_model=ArtifactUploadResponse)(upload_text_artifact)


async def transcribe_upload(audio: UploadFile = File(...), language: str | None = Form(default=None)) -> dict[str, object]:
    try:
        async with _temporary_upload(
            audio,
            purpose="workflow_input",
            allowed_types=_AUDIO_TYPES,
            require_storage=False,
        ) as (temporary_path, source_artifact):
            argument = json.dumps({"audio_path": temporary_path, "language": language})
            response = json.loads(tools.execute("transcribe", argument))
            if source_artifact:
                response["source_artifact_id"] = source_artifact["id"]
            return response
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


app.post("/v1/tools/transcribe")(transcribe_upload)


def list_tools() -> list[ToolDescriptor]:
    return tools.list_descriptors()


app.get("/v1/tools", response_model=list[ToolDescriptor])(list_tools)


def run_workflow(request: WorkflowExecutionRequest) -> WorkflowRunResponse:
    if draft_store is None:
        raise RuntimeError("Draft store is not initialized.")

    def resolve_agent(agent_id: str) -> AgentDefinition:
        saved = draft_store.get(agent_id)
        if saved is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail=f"Agent draft '{agent_id}' not found.")
        return saved[1]

    workflow_runtime = WorkflowRuntime(runtime, resolve_agent, run_store, tools, artifact_store)
    return workflow_runtime.run(request.workflow, request.input, request.user_id)


app.post("/v1/workflows/run", response_model=WorkflowRunResponse)(run_workflow)


def save_workflow(workflow: WorkflowDefinition) -> WorkflowDraftResponse:
    if workflow_store is None:
        raise RuntimeError("Workflow store is not initialized.")
    version = workflow_store.save(workflow)
    saved = workflow.model_copy(update={"version": version})
    return WorkflowDraftResponse(workflow=saved, version=version)


app.post("/v1/workflows", response_model=WorkflowDraftResponse)(save_workflow)


def list_workflows() -> list[WorkflowSummary]:
    if workflow_store is None:
        raise RuntimeError("Workflow store is not initialized.")
    return [WorkflowSummary(id=workflow_id, name=name, version=version) for workflow_id, name, version in workflow_store.list()]


app.get("/v1/workflows", response_model=list[WorkflowSummary])(list_workflows)


def get_workflow(workflow_id: str) -> WorkflowDraftResponse:
    if workflow_store is None:
        raise RuntimeError("Workflow store is not initialized.")
    saved = workflow_store.get(workflow_id)
    if saved is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    version, workflow = saved
    return WorkflowDraftResponse(workflow=workflow, version=version)


app.get("/v1/workflows/{workflow_id}", response_model=WorkflowDraftResponse)(get_workflow)


def delete_workflow(workflow_id: str) -> Response:
    if workflow_store is None:
        raise RuntimeError("Workflow store is not initialized.")
    if not workflow_store.delete(workflow_id):
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.delete("/v1/workflows/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)(delete_workflow)


def save_draft(agent: AgentDefinition) -> DraftResponse:
    if draft_store is None:
        raise RuntimeError("Draft store is not initialized.")
    return DraftResponse(agent=agent, version=draft_store.save(agent))


app.post("/v1/agents/drafts", response_model=DraftResponse)(save_draft)


def list_drafts() -> list[DraftSummary]:
    if draft_store is None:
        raise RuntimeError("Draft store is not initialized.")
    return [DraftSummary(id=agent_id, name=name, version=version) for agent_id, name, version in draft_store.list()]


app.get("/v1/agents/drafts", response_model=list[DraftSummary])(list_drafts)


def get_draft(agent_id: str) -> DraftResponse:
    if draft_store is None:
        raise RuntimeError("Draft store is not initialized.")
    saved = draft_store.get(agent_id)
    if saved is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Agent draft not found.")
    version, agent = saved
    return DraftResponse(agent=agent, version=version)


app.get("/v1/agents/drafts/{agent_id}", response_model=DraftResponse)(get_draft)


def delete_draft(agent_id: str) -> Response:
    if draft_store is None:
        raise RuntimeError("Draft store is not initialized.")
    if not draft_store.delete(agent_id):
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Agent draft not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.delete("/v1/agents/drafts/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)(delete_draft)