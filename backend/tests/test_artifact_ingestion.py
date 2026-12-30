import asyncio
from io import BytesIO
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.datastructures import Headers, UploadFile
from botocore.exceptions import ClientError

from app import main
from app.artifacts.store import ArtifactStore
from app.models.artifact import TextArtifactRequest


class FakeS3Client:
    def __init__(self) -> None:
        self.buckets: set[str] = set()
        self.objects: dict[tuple[str, str], bytes] = {}
        self.content_types: dict[tuple[str, str], str] = {}

    def head_bucket(self, Bucket: str) -> None:
        if Bucket not in self.buckets:
            raise ClientError({"Error": {"Code": "404"}}, "HeadBucket")

    def create_bucket(self, Bucket: str) -> None:
        self.buckets.add(Bucket)

    def upload_fileobj(self, source, bucket: str, key: str, ExtraArgs: dict[str, str]) -> None:
        object_id = (bucket, key)
        self.objects[object_id] = source.read()
        self.content_types[object_id] = ExtraArgs["ContentType"]

    def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:
        object_id = (Bucket, Key)
        self.objects[object_id] = Body
        self.content_types[object_id] = ContentType

    def get_object(self, Bucket: str, Key: str) -> dict[str, BytesIO]:
        return {"Body": BytesIO(self.objects[(Bucket, Key)])}


def _upload(filename: str, content_type: str, content: bytes) -> UploadFile:
    return UploadFile(
        file=BytesIO(content),
        filename=filename,
        headers=Headers({"content-type": content_type}),
    )


def test_upload_artifact_stores_image_and_cleans_temporary_file(monkeypatch: pytest.MonkeyPatch) -> None:
    store = ArtifactStore(bucket="test-artifacts", s3_client=FakeS3Client())
    monkeypatch.setattr(main, "artifact_store", store)
    paths: list[Path] = []
    create_tempfile = main.tempfile.NamedTemporaryFile

    def capture_tempfile(*args, **kwargs):
        temporary_file = create_tempfile(*args, **kwargs)
        paths.append(Path(temporary_file.name))
        return temporary_file

    monkeypatch.setattr(main.tempfile, "NamedTemporaryFile", capture_tempfile)
    payload = b"\x89PNG\r\n\x1a\nimage-data"

    response = asyncio.run(main.upload_artifact(_upload("receipt.png", "image/png", payload)))

    assert response.kind == "input_file"
    assert response.filename == "receipt.png"
    assert response.content_type == "image/png"
    assert response.size_bytes == len(payload)
    assert store.read_content(response.id) == payload
    assert len(paths) == 1
    assert not paths[0].exists()


def test_upload_artifact_stores_markdown_as_utf8_text(monkeypatch: pytest.MonkeyPatch) -> None:
    store = ArtifactStore(bucket="test-artifacts", s3_client=FakeS3Client())
    monkeypatch.setattr(main, "artifact_store", store)
    content = "Orçamento do Hyundai HB20.".encode("utf-8")

    response = asyncio.run(main.upload_artifact(_upload("orcamento.md", "text/markdown", content)))

    assert response.kind == "input_file"
    assert response.content_type == "text/markdown"
    assert store.read_content(response.id) == content


def test_upload_artifact_stores_validated_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    store = ArtifactStore(bucket="test-artifacts", s3_client=FakeS3Client())
    monkeypatch.setattr(main, "artifact_store", store)
    validated: list[bytes] = []
    monkeypatch.setattr(main, "validate_pdf_document", validated.append)
    content = b"%PDF-1.7\nvalid-pdf-content"

    response = asyncio.run(main.upload_artifact(_upload("orcamento.pdf", "application/pdf", content)))

    assert response.content_type == "application/pdf"
    assert store.read_content(response.id) == content
    assert validated == [content]


def test_upload_artifact_rejects_non_utf8_markdown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "artifact_store", ArtifactStore(s3_client=FakeS3Client()))

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.upload_artifact(_upload("message.md", "text/markdown", b"\xff")))

    assert error.value.status_code == 415


def test_upload_artifact_rejects_mismatched_content_and_cleans_temporary_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "artifact_store", ArtifactStore(s3_client=FakeS3Client()))
    paths: list[Path] = []
    create_tempfile = main.tempfile.NamedTemporaryFile

    def capture_tempfile(*args, **kwargs):
        temporary_file = create_tempfile(*args, **kwargs)
        paths.append(Path(temporary_file.name))
        return temporary_file

    monkeypatch.setattr(main.tempfile, "NamedTemporaryFile", capture_tempfile)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.upload_artifact(_upload("receipt.png", "image/png", b"not-a-png")))

    assert error.value.status_code == 415
    assert len(paths) == 1
    assert not paths[0].exists()


def test_upload_artifact_enforces_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "artifact_store", ArtifactStore(s3_client=FakeS3Client()))
    monkeypatch.setattr(main, "_MAX_UPLOAD_BYTES", 8)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.upload_artifact(_upload("receipt.png", "image/png", b"\x89PNG\r\n\x1a\nx")))

    assert error.value.status_code == 413


def test_upload_text_artifact_persists_utf8_text(monkeypatch: pytest.MonkeyPatch) -> None:
    store = ArtifactStore(bucket="test-artifacts", s3_client=FakeS3Client())
    monkeypatch.setattr(main, "artifact_store", store)
    text = "Manutenção do carro HB20x."

    response = main.upload_text_artifact(TextArtifactRequest(text=text))

    assert response.kind == "input_text"
    assert response.content_type == "text/plain; charset=utf-8"
    assert store.read_content(response.id) == text.encode("utf-8")


def test_upload_text_artifact_limits_encoded_size(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "artifact_store", ArtifactStore(s3_client=FakeS3Client()))
    monkeypatch.setattr(main, "_MAX_TEXT_BYTES", 1)

    with pytest.raises(HTTPException) as error:
        main.upload_text_artifact(TextArtifactRequest(text="é"))

    assert error.value.status_code == 413


def test_transcribe_route_keeps_legacy_response_without_artifact_storage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "artifact_store", None)
    monkeypatch.setattr(
        main.tools,
        "execute",
        lambda _name, _argument: json.dumps({"type": "transcript", "text": "transcribed"}),
    )
    audio = b"RIFF\x04\x00\x00\x00WAVE"

    response = asyncio.run(main.transcribe_upload(_upload("recording.wav", "audio/wav", audio), language=None))

    assert response == {"type": "transcript", "text": "transcribed"}
