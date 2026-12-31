import asyncio
import logging
import os
import tempfile
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from threading import BoundedSemaphore, Thread
from time import perf_counter
from typing import Any, AsyncIterator
from uuid import UUID, uuid4

from fastapi import FastAPI, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware

from app.agents.store import AgentDraftStore
from app.artifacts.store import ArtifactStore
from app.graph.checkpoint import PostgresCheckpointer
from app.graph.hello import ModelResponse, OpenAIModel, OllamaModel, deterministic_model
from app.graph.runtime import AgentRuntime
from app.graph.workflow import WorkflowOutputValidationError, WorkflowRuntime
from app.memory.store import InMemoryStore
from app.models.artifact import ArtifactUploadResponse, TextArtifactRequest
from app.models.agent import (
    AgentCatalogSummary,
    AgentDefinition,
    DraftResponse,
    DraftSummary,
    RunRequest,
    RunResponse,
    ToolDescriptor,
)
from app.models.maintenance import (
    MaintenanceExtraction,
    MaintenanceExtractionError,
    MaintenanceExtractionRequest,
    MaintenanceExtractionRunResponse,
)
from app.models.workflow import (
    WorkflowDefinition,
    WorkflowDraftResponse,
    WorkflowExecutionRequest,
    WorkflowRun,
    WorkflowRunResponse,
    WorkflowSummary,
)
from app.models.processing import ProcessorInput
from app.observability.langfuse import LangfuseClient
from app.observability.runs import RunStore
from app.processors.audio import AudioTranscriptionProcessor
from app.processors.pdf import PDFTextProcessor, validate_pdf_document
from app.processors.registry import ProcessorRegistry
from app.processors.tools import register_artifact_text_tool
from app.processors.vision import VisionModelProcessor
from app.tools.registry import ToolRegistry
from app.tools.sandbox import SandboxedTool
from app.tools.transcription import FasterWhisperTranscriptionTool
from app.workflows.maintenance import (
    DEFAULT_MAINTENANCE_MODEL,
    DEFAULT_MAINTENANCE_RESPONSE_BYTES,
    MAINTENANCE_AGENT_ID,
    MAINTENANCE_WORKFLOW_ID,
    MaintenanceExtractionOutputError,
    ensure_maintenance_workflow,
    maintenance_extraction_agent,
    register_maintenance_validation_tool,
)
from app.workflows.store import WorkflowDefinitionStore

checkpointer: PostgresCheckpointer | None = None
draft_store: AgentDraftStore | None = None
run_store: RunStore | None = None
workflow_store: WorkflowDefinitionStore | None = None
artifact_store: ArtifactStore | None = None
logger = logging.getLogger(__name__)
_MAINTENANCE_TIMEOUT_SECONDS = float(os.getenv("MAINTENANCE_EXTRACTION_TIMEOUT_SECONDS", "120"))
_MAINTENANCE_MODEL_TIMEOUT_SECONDS = float(os.getenv("MAINTENANCE_MODEL_TIMEOUT_SECONDS", "90"))
_MAX_MAINTENANCE_RESPONSE_BYTES = DEFAULT_MAINTENANCE_RESPONSE_BYTES
_MAINTENANCE_EXECUTION_SLOTS = BoundedSemaphore(4)
_maintenance_tracer = LangfuseClient()


class _AsyncLangfuseTracer:
    def __init__(self, tracer: LangfuseClient) -> None:
        self._tracer = tracer

    def record_generation(self, **kwargs: Any) -> None:
        def record() -> None:
            try:
                self._tracer.record_generation(**kwargs)
            except RuntimeError:
                logger.warning("Langfuse tracing failed for a maintenance workflow generation.", exc_info=True)

        Thread(target=record, name="maintenance-workflow-trace", daemon=True).start()


_maintenance_async_tracer = _AsyncLangfuseTracer(_maintenance_tracer)


def _create_maintenance_model(model_name: str) -> OpenAIModel | OllamaModel:
    if model_name.startswith("gpt-"):
        return OpenAIModel(model_name, timeout=_MAINTENANCE_MODEL_TIMEOUT_SECONDS)
    return OllamaModel(model_name, timeout=_MAINTENANCE_MODEL_TIMEOUT_SECONDS)


_maintenance_model_name = os.getenv("MAINTENANCE_MODEL", DEFAULT_MAINTENANCE_MODEL)
_maintenance_model = _create_maintenance_model(_maintenance_model_name)
_vision_model_name = os.getenv("MAINTENANCE_VISION_MODEL")
_maintenance_vision_model = (
    OllamaModel(_vision_model_name, timeout=_MAINTENANCE_MODEL_TIMEOUT_SECONDS)
    if _vision_model_name
    else None
)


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
    ensure_maintenance_workflow(workflow_store, _maintenance_model.model)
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
audio_transcription_processor = AudioTranscriptionProcessor(lambda argument: tools.execute("transcribe", argument))
processor_registry = ProcessorRegistry()
processor_registry.register("audio.transcribe", audio_transcription_processor)
_agent_models = {
    "local-deterministic": deterministic_model,
    "qwen3:14b": OllamaModel("qwen3:14b"),
    "gpt-4o-mini": OpenAIModel("gpt-4o-mini"),
    "gpt-5.4-mini": OpenAIModel("gpt-5.4-mini"),
    "gpt-6-luna": OpenAIModel("gpt-6-luna"),
}
_agent_models[_maintenance_model.model] = _maintenance_model

runtime = AgentRuntime(
    tools=tools,
    memory=InMemoryStore(),
    model=OllamaModel(),
    models=_agent_models,
    tracer=_maintenance_tracer,
)


def health() -> dict[str, str]:
    return {"status": "ok"}


app.get("/health")(health)


def run_agent(agent: AgentDefinition, request: RunRequest) -> RunResponse:
    return runtime.run(agent, request)


app.post("/v1/agents/run", response_model=RunResponse)(run_agent)


def list_runs(
    limit: int = Query(default=50, ge=1, le=100),
    kind: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
) -> dict[str, Any]:
    if run_store is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Run store is not initialized.")
    return {"items": run_store.list_runs(limit=limit, kind=kind, status=status_filter)}


def get_run(run_id: UUID) -> dict[str, Any]:
    if run_store is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Run store is not initialized.")
    run_detail = run_store.get_run(str(run_id))
    if run_detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    return run_detail


app.get("/v1/runs")(list_runs)
app.get("/v1/runs/{run_id}")(get_run)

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
_DOCUMENT_TYPES = {
    ".md": ({"text/markdown", "text/x-markdown", "text/plain", "application/octet-stream"}, "text/markdown"),
    ".pdf": ({"application/pdf", "application/octet-stream"}, "application/pdf"),
}
_UPLOAD_TYPES = {**_AUDIO_TYPES, **_IMAGE_TYPES, **_DOCUMENT_TYPES}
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
    if suffix == ".pdf":
        return header.startswith(b"%PDF-")
    if suffix == ".md":
        return True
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
        resolved_content_type = supported[1] if suffix in _DOCUMENT_TYPES else content_type or supported[1]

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
        if suffix == ".md":
            if total_bytes > _MAX_TEXT_BYTES:
                raise HTTPException(status_code=413, detail="Markdown input must not exceed 1 MiB.")
            try:
                markdown_text = Path(temporary_path).read_text(encoding="utf-8")
            except UnicodeDecodeError as error:
                raise HTTPException(status_code=415, detail="Markdown files must contain valid UTF-8 text.") from error
            if not markdown_text.strip():
                raise HTTPException(status_code=415, detail="Markdown files must not be empty.")
        if suffix == ".pdf":
            try:
                pdf_content = await asyncio.to_thread(Path(temporary_path).read_bytes)
                await asyncio.to_thread(validate_pdf_document, pdf_content)
            except ValueError as error:
                raise HTTPException(status_code=415, detail=str(error)) from error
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
            execution = audio_transcription_processor.process_file(temporary_path, language)
            response = audio_transcription_processor.legacy_response(execution)
            if source_artifact:
                response["source_artifact_id"] = source_artifact["id"]
            return response
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


app.post("/v1/tools/transcribe")(transcribe_upload)


def _record_maintenance_generation(
    *,
    prompt: str,
    response: ModelResponse,
    model_name: str,
    run_id: str,
    trace_id: str,
    started_at: float,
    name: str = "maintenance-extraction",
    metadata: dict[str, str] | None = None,
) -> None:
    def record() -> None:
        try:
            _maintenance_tracer.record_generation(
                name=name,
                input_text=prompt,
                output_text=response.content,
                model=model_name,
                trace_id=trace_id,
                duration_ms=(perf_counter() - started_at) * 1000,
                usage=response.usage,
                metadata=metadata or {"run_id": run_id, "contract_version": "1.0"},
            )
        except RuntimeError:
            logger.warning("Langfuse tracing failed for maintenance extraction run %s.", run_id, exc_info=True)

    Thread(target=record, name="maintenance-extraction-trace", daemon=True).start()


def _generate_vision_output(
    processor_input: ProcessorInput,
    prompt: str,
    image: bytes,
    content_type: str,
) -> str:
    if _maintenance_vision_model is None:
        raise RuntimeError("MAINTENANCE_VISION_MODEL is not configured.")
    run_id = processor_input.options.get("run_id")
    trace_id = processor_input.options.get("trace_id")
    if (run_id is None) != (trace_id is None) or (
        run_id is not None and (not isinstance(run_id, str) or not isinstance(trace_id, str))
    ):
        raise RuntimeError("Vision processing run and trace context are invalid.")
    started_at = perf_counter()
    response = _maintenance_vision_model.generate_with_image(prompt, image, content_type)
    if len(response.content.encode("utf-8")) > _MAX_MAINTENANCE_RESPONSE_BYTES:
        raise MaintenanceExtractionOutputError("Vision model output exceeds the 1 MiB response limit.")
    if run_id is not None and trace_id is not None:
        _record_maintenance_generation(
            prompt=prompt,
            response=response,
            model_name=_maintenance_vision_model.model,
            run_id=run_id,
            trace_id=trace_id,
            started_at=started_at,
            name="image-vision",
            metadata={"run_id": run_id, "processor": "image.vision"},
        )
    return response.content


if _maintenance_vision_model is not None:
    vision_processor = VisionModelProcessor(
        _generate_vision_output,
        provider="ollama",
        model=_maintenance_vision_model.model,
    )
    processor_registry.register("image.vision", vision_processor)
else:
    vision_processor = None


processor_registry.register("pdf.extract_text", PDFTextProcessor(vision_processor))
register_artifact_text_tool(tools, lambda: artifact_store, processor_registry)
register_maintenance_validation_tool(tools)


class _BoundedMaintenanceModel:
    def __init__(self, model: OpenAIModel | OllamaModel) -> None:
        self._model = model
        self.model = model.model

    def __call__(self, prompt: str) -> str:
        return self.generate(prompt).content

    def generate(self, prompt: str) -> ModelResponse:
        response = self._model.generate(prompt)
        if len(response.content.encode("utf-8")) > _MAX_MAINTENANCE_RESPONSE_BYTES:
            raise MaintenanceExtractionOutputError("Maintenance model output exceeds the 1 MiB response limit.")
        return response


def _invoke_maintenance_workflow(
    workflow: WorkflowDefinition,
    workflow_run: WorkflowRun,
    persisted_input: dict[str, Any],
) -> WorkflowRunResponse:
    if run_store is None:
        raise RuntimeError("Run store is not initialized.")
    bounded_model = _BoundedMaintenanceModel(_maintenance_model)
    agent = maintenance_extraction_agent(bounded_model.model)
    workflow_tools = ToolRegistry()
    register_artifact_text_tool(workflow_tools, lambda: artifact_store, processor_registry)
    register_maintenance_validation_tool(
        workflow_tools,
        max_response_bytes=_MAX_MAINTENANCE_RESPONSE_BYTES,
    )
    agent_runtime = AgentRuntime(
        tools=workflow_tools,
        memory=InMemoryStore(),
        models={bounded_model.model: bounded_model},
        tracer=_maintenance_async_tracer,
        run_store=run_store,
    )

    def resolve_agent(agent_id: str) -> AgentDefinition:
        if agent_id == MAINTENANCE_AGENT_ID:
            return agent
        if draft_store is None:
            raise RuntimeError("Agent draft store is not initialized.")
        saved = draft_store.get(agent_id)
        if saved is None:
            raise ValueError(f"Agent draft '{agent_id}' not found.")
        return saved[1]

    workflow_runtime = WorkflowRuntime(
        agent_runtime,
        resolve_agent,
        run_store=run_store,
        tools=workflow_tools,
        artifact_store=artifact_store,
    )
    return workflow_runtime.run(
        workflow,
        workflow_run.input,
        workflow_run=workflow_run,
        persisted_input=persisted_input,
    )


def _maintenance_error_response(
    error: Exception,
    run_id: str,
    trace_id: str,
    *,
    failed_node: str | None = None,
    timeout_seconds: float | None = None,
) -> HTTPException:
    if isinstance(error, KeyError):
        status_code, code = status.HTTP_404_NOT_FOUND, "artifact_not_found"
    elif isinstance(error, (MaintenanceExtractionOutputError, WorkflowOutputValidationError)):
        status_code, code = status.HTTP_502_BAD_GATEWAY, "invalid_model_output"
    elif isinstance(error, ValueError):
        status_code, code = status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_extraction_input"
    elif isinstance(error, (TimeoutError, asyncio.TimeoutError)) or isinstance(error.__cause__, TimeoutError):
        status_code, code = status.HTTP_504_GATEWAY_TIMEOUT, "extraction_timeout"
    elif isinstance(error, RuntimeError):
        status_code, code = status.HTTP_503_SERVICE_UNAVAILABLE, "extraction_unavailable"
    else:
        status_code, code = status.HTTP_500_INTERNAL_SERVER_ERROR, "extraction_failed"
    message = str(error) or "Maintenance extraction failed."
    if code == "extraction_timeout" and not str(error):
        timeout_seconds = timeout_seconds or _MAINTENANCE_TIMEOUT_SECONDS
        message = _maintenance_timeout_message(timeout_seconds, failed_node)
    provider = (
        "ollama"
        if isinstance(_maintenance_model, OllamaModel)
        else "openai"
        if isinstance(_maintenance_model, OpenAIModel)
        else None
    )
    detail = MaintenanceExtractionError(
        code=code,
        message=message[:1000],
        run_id=run_id,
        trace_id=trace_id,
        failed_node=failed_node,
        provider=provider,
        model_name=getattr(_maintenance_model, "model", None),
        timeout_seconds=timeout_seconds if code == "extraction_timeout" else None,
    )
    return HTTPException(status_code=status_code, detail=detail.model_dump(mode="json"))


def _maintenance_timeout_message(timeout_seconds: float, failed_node: str | None) -> str:
    stage = f" while node '{failed_node}' was running" if failed_node else ""
    return f"Workflow execution exceeded its {timeout_seconds:g}s timeout{stage}."


async def extract_maintenance(
    request: MaintenanceExtractionRequest,
) -> MaintenanceExtractionRunResponse:
    if _MAINTENANCE_TIMEOUT_SECONDS <= 0 or _MAINTENANCE_MODEL_TIMEOUT_SECONDS <= 0:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invalid extraction timeout configuration.",
        )
    if not _MAINTENANCE_EXECUTION_SLOTS.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Maintenance extraction capacity is temporarily exhausted.",
        )
    if run_store is None:
        _MAINTENANCE_EXECUTION_SLOTS.release()
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Run store is not initialized.")
    if workflow_store is None:
        _MAINTENANCE_EXECUTION_SLOTS.release()
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Workflow store is not initialized.")

    run_id = str(uuid4())
    trace_id = str(uuid4())
    input_metadata: dict[str, Any] = {"modality": "text" if request.text is not None else "artifact"}
    if request.artifact_id is not None:
        input_metadata["input_artifact_id"] = str(request.artifact_id)
    else:
        input_metadata["text_sha256"] = sha256(request.text.encode("utf-8")).hexdigest()

    try:
        workflow = ensure_maintenance_workflow(workflow_store, _maintenance_model.model)
    except Exception as error:
        _MAINTENANCE_EXECUTION_SLOTS.release()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Maintenance workflow is not available.",
        ) from error

    workflow_input = request.model_dump(mode="json", exclude_none=True)
    workflow_run = WorkflowRun(
        id=run_id,
        workflow_id=workflow.id,
        workflow_version=workflow.version,
        status="running",
        input=workflow_input,
        trace_id=trace_id,
    )
    started_at = perf_counter()
    execution = asyncio.create_task(
        asyncio.to_thread(_invoke_maintenance_workflow, workflow, workflow_run, input_metadata)
    )
    try:
        workflow_response = await asyncio.wait_for(
            asyncio.shield(execution),
            timeout=_MAINTENANCE_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError as error:
        def release_timed_out_execution(task: asyncio.Task[Any]) -> None:
            _MAINTENANCE_EXECUTION_SLOTS.release()
            if not task.cancelled():
                task.exception()

        execution.add_done_callback(release_timed_out_execution)
        workflow_run.status = "failed"
        failed_node = workflow_run.current_node
        workflow_run.error = _maintenance_timeout_message(_MAINTENANCE_TIMEOUT_SECONDS, failed_node)
        workflow_run.duration_ms = (perf_counter() - started_at) * 1000
        run_store.fail_workflow(workflow_run)
        raise _maintenance_error_response(
            error,
            run_id,
            trace_id,
            failed_node=failed_node,
            timeout_seconds=_MAINTENANCE_TIMEOUT_SECONDS,
        ) from error
    except Exception as error:
        _MAINTENANCE_EXECUTION_SLOTS.release()
        if workflow_run.status == "running":
            workflow_run.status = "failed"
            workflow_run.error = str(error)
            workflow_run.duration_ms = (perf_counter() - started_at) * 1000
            run_store.fail_workflow(workflow_run)
        raise _maintenance_error_response(
            error,
            run_id,
            trace_id,
            failed_node=workflow_run.current_node,
            timeout_seconds=(
                _MAINTENANCE_MODEL_TIMEOUT_SECONDS
                if isinstance(error.__cause__, TimeoutError)
                else _MAINTENANCE_TIMEOUT_SECONDS
            ),
        ) from error

    _MAINTENANCE_EXECUTION_SLOTS.release()
    try:
        prepared_source = next(
            artifact.content
            for artifact in workflow_response.run.artifacts
            if artifact.source_node_id == "prepare-source"
        )
        output = workflow_response.output.content
        if not isinstance(prepared_source, dict) or not isinstance(output, dict):
            raise RuntimeError("Maintenance workflow returned an invalid structured result.")
        if output.get("contract_version") != "1.0":
            raise MaintenanceExtractionOutputError("Maintenance workflow returned an unsupported contract version.")
        result = MaintenanceExtraction.model_validate(output.get("result"))
        input_artifact_id = prepared_source.get("source_artifact_id")
        output_artifact_id = workflow_response.output.id if artifact_store else None
        response_data: dict[str, Any] = {
            "contract_version": "1.0",
            "run_id": run_id,
            "trace_id": trace_id,
            "status": "completed",
            "input_artifact_id": input_artifact_id,
            "output_artifact_id": output_artifact_id,
            "result": result.model_dump(mode="json"),
        }
        size_check = MaintenanceExtractionRunResponse.model_validate(
            response_data
        )
        if len(size_check.model_dump_json().encode("utf-8")) > _MAX_MAINTENANCE_RESPONSE_BYTES:
            raise MaintenanceExtractionOutputError(
                "Maintenance extraction response exceeds the 1 MiB synchronous response limit."
            )
        response = MaintenanceExtractionRunResponse.model_validate(response_data)
        return response
    except Exception as error:
        workflow_run.status = "failed"
        workflow_run.error = str(error)
        workflow_run.duration_ms = (perf_counter() - started_at) * 1000
        run_store.fail_workflow(workflow_run)
        raise _maintenance_error_response(error, run_id, trace_id) from error


app.post(
    "/v1/maintenance/extractions",
    response_model=MaintenanceExtractionRunResponse,
)(extract_maintenance)


def list_tools() -> list[ToolDescriptor]:
    return tools.list_descriptors()


app.get("/v1/tools", response_model=list[ToolDescriptor])(list_tools)


async def _run_managed_maintenance_workflow(
    request: WorkflowExecutionRequest,
) -> WorkflowRunResponse:
    if _MAINTENANCE_TIMEOUT_SECONDS <= 0 or _MAINTENANCE_MODEL_TIMEOUT_SECONDS <= 0:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invalid extraction timeout configuration.",
        )
    try:
        extraction_request = MaintenanceExtractionRequest.model_validate(request.input)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    if run_store is None or workflow_store is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Workflow stores are not initialized.")
    saved = workflow_store.get(MAINTENANCE_WORKFLOW_ID)
    if saved is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Managed workflow is not registered.")
    workflow = saved[1]
    if not _MAINTENANCE_EXECUTION_SLOTS.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Maintenance extraction capacity is temporarily exhausted.",
        )

    run_id = str(uuid4())
    trace_id = str(uuid4())
    workflow_input = extraction_request.model_dump(mode="json", exclude_none=True)
    input_metadata: dict[str, Any] = {"modality": "text" if extraction_request.text is not None else "artifact"}
    if extraction_request.artifact_id is not None:
        input_metadata["input_artifact_id"] = str(extraction_request.artifact_id)
    else:
        input_metadata["text_sha256"] = sha256(extraction_request.text.encode("utf-8")).hexdigest()
    workflow_run = WorkflowRun(
        id=run_id,
        workflow_id=workflow.id,
        workflow_version=workflow.version,
        status="running",
        input=workflow_input,
        trace_id=trace_id,
    )
    started_at = perf_counter()
    execution = asyncio.create_task(
        asyncio.to_thread(_invoke_maintenance_workflow, workflow, workflow_run, input_metadata)
    )
    try:
        response = await asyncio.wait_for(
            asyncio.shield(execution),
            timeout=_MAINTENANCE_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError as error:
        def release_timed_out_execution(task: asyncio.Task[Any]) -> None:
            _MAINTENANCE_EXECUTION_SLOTS.release()
            if not task.cancelled():
                task.exception()

        execution.add_done_callback(release_timed_out_execution)
        workflow_run.status = "failed"
        failed_node = workflow_run.current_node
        workflow_run.error = _maintenance_timeout_message(_MAINTENANCE_TIMEOUT_SECONDS, failed_node)
        workflow_run.duration_ms = (perf_counter() - started_at) * 1000
        run_store.fail_workflow(workflow_run)
        raise _maintenance_error_response(
            error,
            run_id,
            trace_id,
            failed_node=failed_node,
            timeout_seconds=_MAINTENANCE_TIMEOUT_SECONDS,
        ) from error
    except Exception as error:
        _MAINTENANCE_EXECUTION_SLOTS.release()
        if workflow_run.status == "running":
            workflow_run.status = "failed"
            workflow_run.error = str(error)
            workflow_run.duration_ms = (perf_counter() - started_at) * 1000
            run_store.fail_workflow(workflow_run)
        raise _maintenance_error_response(
            error,
            run_id,
            trace_id,
            failed_node=workflow_run.current_node,
            timeout_seconds=(
                _MAINTENANCE_MODEL_TIMEOUT_SECONDS
                if isinstance(error.__cause__, TimeoutError)
                else _MAINTENANCE_TIMEOUT_SECONDS
            ),
        ) from error

    _MAINTENANCE_EXECUTION_SLOTS.release()
    return response


async def run_workflow(request: WorkflowExecutionRequest) -> WorkflowRunResponse:
    if request.workflow.id == MAINTENANCE_WORKFLOW_ID:
        return await _run_managed_maintenance_workflow(request)
    if draft_store is None:
        raise RuntimeError("Draft store is not initialized.")

    def resolve_agent(agent_id: str) -> AgentDefinition:
        if agent_id == MAINTENANCE_AGENT_ID:
            return maintenance_extraction_agent(_maintenance_model.model)
        saved = draft_store.get(agent_id)
        if saved is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail=f"Agent draft '{agent_id}' not found.")
        return saved[1]

    workflow_runtime = WorkflowRuntime(runtime, resolve_agent, run_store, tools, artifact_store)
    return await asyncio.to_thread(
        workflow_runtime.run,
        request.workflow,
        request.input,
        request.user_id,
    )


app.post("/v1/workflows/run", response_model=WorkflowRunResponse)(run_workflow)


def save_workflow(workflow: WorkflowDefinition) -> WorkflowDraftResponse:
    if workflow_store is None:
        raise RuntimeError("Workflow store is not initialized.")
    if workflow.id == MAINTENANCE_WORKFLOW_ID:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Built-in workflows are platform-managed.")
    version = workflow_store.save(workflow)
    saved = workflow.model_copy(update={"version": version})
    return WorkflowDraftResponse(workflow=saved, version=version)


app.post("/v1/workflows", response_model=WorkflowDraftResponse)(save_workflow)


def list_workflows() -> list[WorkflowSummary]:
    if workflow_store is None:
        raise RuntimeError("Workflow store is not initialized.")
    return [
        WorkflowSummary(
            id=workflow_id,
            name=name,
            version=version,
            managed=workflow_id == MAINTENANCE_WORKFLOW_ID,
        )
        for workflow_id, name, version in workflow_store.list()
    ]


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
    if workflow_id == MAINTENANCE_WORKFLOW_ID:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Built-in workflows are platform-managed.")
    if not workflow_store.delete(workflow_id):
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.delete("/v1/workflows/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)(delete_workflow)


def save_draft(agent: AgentDefinition) -> DraftResponse:
    if draft_store is None:
        raise RuntimeError("Draft store is not initialized.")
    if agent.id == MAINTENANCE_AGENT_ID:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Built-in agents are platform-managed.")
    return DraftResponse(agent=agent, version=draft_store.save(agent))


app.post("/v1/agents/drafts", response_model=DraftResponse)(save_draft)


def list_drafts() -> list[DraftSummary]:
    if draft_store is None:
        raise RuntimeError("Draft store is not initialized.")
    return [DraftSummary(id=agent_id, name=name, version=version) for agent_id, name, version in draft_store.list()]


app.get("/v1/agents/drafts", response_model=list[DraftSummary])(list_drafts)


def list_agent_catalog() -> list[AgentCatalogSummary]:
    if draft_store is None:
        raise RuntimeError("Draft store is not initialized.")
    catalog = [
        AgentCatalogSummary(id=agent_id, name=name, version=version)
        for agent_id, name, version in draft_store.list()
        if agent_id != MAINTENANCE_AGENT_ID
    ]
    managed_agent = maintenance_extraction_agent(_maintenance_model.model)
    catalog.append(
        AgentCatalogSummary(
            id=managed_agent.id,
            name=managed_agent.name,
            managed=True,
        )
    )
    return catalog


app.get("/v1/agents/catalog", response_model=list[AgentCatalogSummary])(list_agent_catalog)


def get_overview() -> dict[str, int | None]:
    if draft_store is None or workflow_store is None or run_store is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Overview stores are not initialized.")
    return {
        "agents_count": len(list_agent_catalog()),
        "workflows_count": len(list_workflows()),
        "runs_count": run_store.count_runs(),
    }


app.get("/v1/overview")(get_overview)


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
    if agent_id == MAINTENANCE_AGENT_ID:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Built-in agents are platform-managed.")
    if not draft_store.delete(agent_id):
        raise HTTPException(status_code=404, detail="Agent draft not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.delete("/v1/agents/drafts/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)(delete_draft)