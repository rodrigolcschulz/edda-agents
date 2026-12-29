import asyncio
import json
import logging
import os
import tempfile
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from threading import BoundedSemaphore, Thread
from time import perf_counter
from typing import Any, AsyncIterator
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware

from app.agents.store import AgentDraftStore
from app.artifacts.store import ArtifactStore
from app.graph.checkpoint import PostgresCheckpointer
from app.graph.hello import ModelResponse, OpenAIModel, OllamaModel, deterministic_model
from app.graph.maintenance_extraction import (
    MaintenanceExtractionOutputError,
    build_maintenance_extraction_graph,
)
from app.graph.runtime import AgentRuntime
from app.graph.workflow import WorkflowRuntime
from app.memory.store import InMemoryStore
from app.models.artifact import ArtifactUploadResponse, TextArtifactRequest
from app.models.agent import AgentDefinition, DraftResponse, DraftSummary, RunRequest, RunResponse, ToolDescriptor
from app.models.maintenance import (
    MaintenanceExtraction,
    MaintenanceExtractionError,
    MaintenanceExtractionRequest,
    MaintenanceExtractionRunResponse,
)
from app.models.workflow import (
    Artifact,
    WorkflowDefinition,
    WorkflowDraftResponse,
    WorkflowExecutionRequest,
    WorkflowRunResponse,
    WorkflowSummary,
)
from app.models.processing import ProcessorInput
from app.observability.langfuse import LangfuseClient
from app.observability.runs import RunStore
from app.processors.audio import AudioTranscriptionProcessor
from app.processors.registry import ProcessorRegistry
from app.processors.vision import VisionModelProcessor
from app.tools.registry import ToolRegistry
from app.tools.sandbox import SandboxedTool
from app.tools.transcription import FasterWhisperTranscriptionTool
from app.workflows.store import WorkflowDefinitionStore

checkpointer: PostgresCheckpointer | None = None
draft_store: AgentDraftStore | None = None
run_store: RunStore | None = None
workflow_store: WorkflowDefinitionStore | None = None
artifact_store: ArtifactStore | None = None
logger = logging.getLogger(__name__)
_MAINTENANCE_TIMEOUT_SECONDS = float(os.getenv("MAINTENANCE_EXTRACTION_TIMEOUT_SECONDS", "120"))
_MAINTENANCE_MODEL_TIMEOUT_SECONDS = float(os.getenv("MAINTENANCE_MODEL_TIMEOUT_SECONDS", "90"))
_MAX_MAINTENANCE_RESPONSE_BYTES = 1024 * 1024
_MAINTENANCE_EXECUTION_SLOTS = BoundedSemaphore(4)
_maintenance_tracer = LangfuseClient()
_maintenance_model = OllamaModel(
    os.getenv("MAINTENANCE_MODEL", "qwen3:14b"),
    timeout=_MAINTENANCE_MODEL_TIMEOUT_SECONDS,
)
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
runtime = AgentRuntime(
    tools=tools,
    memory=InMemoryStore(),
    model=OllamaModel(),
    models={
        "local-deterministic": deterministic_model,
        "qwen3:14b": OllamaModel("qwen3:14b"),
        "gpt-4o-mini": OpenAIModel("gpt-4o-mini"),
    },
    tracer=_maintenance_tracer,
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
    if not isinstance(run_id, str) or not isinstance(trace_id, str):
        raise RuntimeError("Vision processing run and trace context are missing.")
    started_at = perf_counter()
    response = _maintenance_vision_model.generate_with_image(prompt, image, content_type)
    if len(response.content.encode("utf-8")) > _MAX_MAINTENANCE_RESPONSE_BYTES:
        raise MaintenanceExtractionOutputError("Vision model output exceeds the 1 MiB response limit.")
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
    processor_registry.register(
        "image.vision",
        VisionModelProcessor(
            _generate_vision_output,
            provider="ollama",
            model=_maintenance_vision_model.model,
        ),
    )


def _maintenance_model_call(
    prompt: str,
    *,
    model: OllamaModel,
    run_id: str,
    trace_id: str,
) -> str:
    started_at = perf_counter()
    response = model.generate(prompt)
    if len(response.content.encode("utf-8")) > _MAX_MAINTENANCE_RESPONSE_BYTES:
        raise MaintenanceExtractionOutputError("Maintenance model output exceeds the 1 MiB response limit.")
    _record_maintenance_generation(
        prompt=prompt,
        response=response,
        model_name=model.model,
        run_id=run_id,
        trace_id=trace_id,
        started_at=started_at,
    )
    return response.content


def _invoke_maintenance_graph(
    request: MaintenanceExtractionRequest,
    run_id: str,
    trace_id: str,
) -> tuple[dict[str, Any], MaintenanceExtraction]:
    if artifact_store is None and request.artifact_id is not None:
        raise RuntimeError("Artifact object storage is not configured.")
    store = artifact_store or ArtifactStore()

    def text_model(prompt: str) -> str:
        return _maintenance_model_call(
            prompt,
            model=_maintenance_model,
            run_id=run_id,
            trace_id=trace_id,
        )

    graph = build_maintenance_extraction_graph(
        text_model,
        store,
        processors=processor_registry,
        processor_context={"run_id": run_id, "trace_id": trace_id},
    )
    graph_input: dict[str, Any]
    if request.text is not None:
        graph_input = {"text": request.text}
    else:
        graph_input = {"artifact_id": str(request.artifact_id), "language": request.language}
    output = graph.invoke(graph_input)
    result = MaintenanceExtraction.model_validate(output["extraction"])
    return output, result


def _maintenance_error_response(
    error: Exception,
    run_id: str,
    trace_id: str,
) -> HTTPException:
    if isinstance(error, KeyError):
        status_code, code = status.HTTP_404_NOT_FOUND, "artifact_not_found"
    elif isinstance(error, MaintenanceExtractionOutputError):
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
    detail = MaintenanceExtractionError(
        code=code,
        message=message[:1000],
        run_id=run_id,
        trace_id=trace_id,
    )
    return HTTPException(status_code=status_code, detail=detail.model_dump(mode="json"))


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

    run_id = str(uuid4())
    trace_id = str(uuid4())
    input_metadata: dict[str, Any] = {"modality": "text" if request.text is not None else "artifact"}
    if request.artifact_id is not None:
        input_metadata["input_artifact_id"] = str(request.artifact_id)
    else:
        input_metadata["text_sha256"] = sha256(request.text.encode("utf-8")).hexdigest()

    try:
        run_store.start_maintenance_extraction(run_id, trace_id, input_metadata)
    except Exception as error:
        _MAINTENANCE_EXECUTION_SLOTS.release()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to create extraction run.",
        ) from error
    started_at = perf_counter()
    try:
        if request.artifact_id and artifact_store and artifact_store.get_metadata(str(request.artifact_id)):
            artifact_store.link_to_run(run_id, str(request.artifact_id), "input")
    except Exception as error:
        _MAINTENANCE_EXECUTION_SLOTS.release()
        run_store.fail_maintenance_extraction(run_id, error, (perf_counter() - started_at) * 1000)
        raise _maintenance_error_response(error, run_id, trace_id) from error

    execution = asyncio.create_task(asyncio.to_thread(_invoke_maintenance_graph, request, run_id, trace_id))
    try:
        output, result = await asyncio.wait_for(
            asyncio.shield(execution),
            timeout=_MAINTENANCE_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError as error:
        def release_timed_out_execution(task: asyncio.Task[Any]) -> None:
            _MAINTENANCE_EXECUTION_SLOTS.release()
            if not task.cancelled():
                task.exception()

        execution.add_done_callback(release_timed_out_execution)
        run_store.fail_maintenance_extraction(run_id, error, (perf_counter() - started_at) * 1000)
        raise _maintenance_error_response(error, run_id, trace_id) from error
    except Exception as error:
        _MAINTENANCE_EXECUTION_SLOTS.release()
        run_store.fail_maintenance_extraction(run_id, error, (perf_counter() - started_at) * 1000)
        raise _maintenance_error_response(error, run_id, trace_id) from error

    _MAINTENANCE_EXECUTION_SLOTS.release()
    input_artifact_id = output.get("source_artifact_id")
    output_artifact_id = None
    response_data: dict[str, Any] = {
        "contract_version": "1.0",
        "run_id": run_id,
        "trace_id": trace_id,
        "status": "completed",
        "input_artifact_id": input_artifact_id,
        "result": result.model_dump(mode="json"),
    }
    try:
        size_check = MaintenanceExtractionRunResponse.model_validate(
            {**response_data, "output_artifact_id": "00000000-0000-0000-0000-000000000000"}
        )
        if len(size_check.model_dump_json().encode("utf-8")) > _MAX_MAINTENANCE_RESPONSE_BYTES:
            raise MaintenanceExtractionOutputError(
                "Maintenance extraction response exceeds the 1 MiB synchronous response limit."
            )
        if artifact_store:
            output_artifact = artifact_store.store_content(
                Artifact(
                    type="maintenance_extraction",
                    content={"contract_version": "1.0", "result": response_data["result"]},
                ),
                run_id,
            )
            output_artifact_id = output_artifact.id
        response_data["output_artifact_id"] = output_artifact_id
        response = MaintenanceExtractionRunResponse.model_validate(response_data)
        if len(response.model_dump_json().encode("utf-8")) > _MAX_MAINTENANCE_RESPONSE_BYTES:
            raise MaintenanceExtractionOutputError(
                "Maintenance extraction response exceeds the 1 MiB synchronous response limit."
            )
        run_store.finish_maintenance_extraction(
            run_id,
            response.model_dump(mode="json"),
            (perf_counter() - started_at) * 1000,
            {
                **input_metadata,
                "modality": output.get("modality", input_metadata["modality"]),
                "input_artifact_id": input_artifact_id,
                "output_artifact_id": output_artifact_id,
            },
        )
        return response
    except Exception as error:
        run_store.fail_maintenance_extraction(run_id, error, (perf_counter() - started_at) * 1000)
        raise _maintenance_error_response(error, run_id, trace_id) from error


app.post(
    "/v1/maintenance/extractions",
    response_model=MaintenanceExtractionRunResponse,
)(extract_maintenance)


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