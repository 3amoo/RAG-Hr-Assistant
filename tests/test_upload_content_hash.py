import hashlib
import json
from io import BytesIO
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import IntegrityError
from starlette.datastructures import Headers, UploadFile

from routes import data as data_routes
from models.enums.AssetTypeEnum import AssetTypeEnum


class FakeAssetStore:
    def __init__(self, assets=None, force_content_conflict=False):
        self.assets = list(assets or [])
        self.force_content_conflict = force_content_conflict

    async def get_asset_by_name_key(self, asset_project_id, asset_name_key):
        return next(
            (
                asset
                for asset in self.assets
                if asset.asset_project_id == asset_project_id
                and asset.asset_name_key == asset_name_key
            ),
            None,
        )

    async def get_all_project_assets(self, asset_project_id, asset_type):
        return [
            asset
            for asset in self.assets
            if asset.asset_project_id == asset_project_id
            and asset.asset_type == asset_type
        ]

    async def set_asset_content_sha256(self, asset_id, content_sha256):
        asset = next(
            item for item in self.assets if item.asset_id == asset_id
        )

        duplicate = next(
            (
                item
                for item in self.assets
                if item.asset_id != asset_id
                and item.asset_project_id == asset.asset_project_id
                and item.asset_content_sha256 == content_sha256
            ),
            None,
        )

        if duplicate is not None:
            return False

        asset.asset_content_sha256 = content_sha256
        return True

    async def get_asset_by_content_sha256(
        self,
        asset_project_id,
        content_sha256,
    ):
        return next(
            (
                asset
                for asset in self.assets
                if asset.asset_project_id == asset_project_id
                and asset.asset_content_sha256 == content_sha256
            ),
            None,
        )

    async def create_asset(self, asset):
        if self.force_content_conflict:
            original_error = SimpleNamespace(
                diag=SimpleNamespace(
                    constraint_name="uq_assets_project_content_sha256"
                )
            )
            raise IntegrityError("INSERT", {}, original_error)

        asset.asset_id = len(self.assets) + 1
        self.assets.append(asset)
        return asset


def _upload(filename, content):
    return UploadFile(
        file=BytesIO(content),
        size=len(content),
        filename=filename,
        headers=Headers({"content-type": "application/pdf"}),
    )


def _existing_asset(
    *,
    asset_id=1,
    project_id=1,
    filename="old.pdf",
    name_key="old.pdf",
    content_sha256=None,
):
    return SimpleNamespace(
        asset_id=asset_id,
        asset_project_id=project_id,
        asset_type=AssetTypeEnum.FILE.value,
        asset_name=filename,
        asset_name_key=name_key,
        asset_content_sha256=content_sha256,
    )


def _install_upload_fakes(monkeypatch, tmp_path, store):
    class FakeProjectModel:
        @classmethod
        async def create_instance(cls, db_client):
            return cls()

        async def get_project_or_create_one(self, project_id):
            return SimpleNamespace(project_id=project_id)

    class FakeAssetModel:
        @classmethod
        async def create_instance(cls, db_client):
            return store

    class FakeDataController:
        size_scale = 1024 * 1024

        def validate_uploaded_file(self, file):
            return True, "valid"

        def validate_file_signature(self, filename, header):
            return True

        def get_asset_name_key(self, filename):
            return filename.casefold()

        def generate_unique_filepath(self, orig_file_name, project_id):
            stored_name = f"new_{len(store.assets)}_{orig_file_name}"
            return str(tmp_path / stored_name), stored_name

    class FakeProjectController:
        def get_project_path(self, project_id):
            return str(tmp_path)

    monkeypatch.setattr(data_routes, "ProjectModel", FakeProjectModel)
    monkeypatch.setattr(data_routes, "AssetModel", FakeAssetModel)
    monkeypatch.setattr(data_routes, "DataController", FakeDataController)
    monkeypatch.setattr(
        data_routes,
        "ProjectController",
        FakeProjectController,
    )

    request = SimpleNamespace(
        app=SimpleNamespace(db_client=object())
    )

    settings = SimpleNamespace(
        FILE_MAX_SIZE=10,
        FILE_UPLOAD_READ_BYTES=4,
    )

    return request, settings


async def _call_upload(filename, content, request, settings):
    return await data_routes.upload_data(
        request=request,
        project_id=1,
        file=_upload(filename, content),
        department_id=None,
        is_general=True,
        doc_type=None,
        effective_date=None,
        language="auto",
        app_settings=settings,
    )


@pytest.mark.asyncio
async def test_same_filename_is_rejected_even_with_different_content(
    monkeypatch,
    tmp_path,
):
    store = FakeAssetStore(
        [
            _existing_asset(
                filename="stored_old.pdf",
                name_key="report.pdf",
            )
        ]
    )
    request, settings = _install_upload_fakes(
        monkeypatch,
        tmp_path,
        store,
    )

    response = await _call_upload(
        "report.pdf",
        b"different content",
        request,
        settings,
    )

    assert response.status_code == 409
    assert len(store.assets) == 1


@pytest.mark.asyncio
async def test_same_content_with_different_filename_is_rejected(
    monkeypatch,
    tmp_path,
):
    content = b"identical document content"
    existing = _existing_asset(filename="stored_old.pdf")

    (tmp_path / existing.asset_name).write_bytes(content)

    store = FakeAssetStore([existing])
    request, settings = _install_upload_fakes(
        monkeypatch,
        tmp_path,
        store,
    )

    response = await _call_upload(
        "another-name.pdf",
        content,
        request,
        settings,
    )

    assert response.status_code == 409
    assert existing.asset_content_sha256 == hashlib.sha256(content).hexdigest()
    assert len(store.assets) == 1
    assert not list(tmp_path.glob("*.uploading"))


@pytest.mark.asyncio
async def test_different_filename_and_different_content_are_allowed(
    monkeypatch,
    tmp_path,
):
    store = FakeAssetStore()
    request, settings = _install_upload_fakes(
        monkeypatch,
        tmp_path,
        store,
    )

    content = b"a genuinely new document"

    response = await _call_upload(
        "new-document.pdf",
        content,
        request,
        settings,
    )

    assert response.status_code == 200
    assert len(store.assets) == 1

    saved_asset = store.assets[0]

    assert saved_asset.asset_name_key == "new-document.pdf"
    assert saved_asset.asset_content_sha256 == hashlib.sha256(content).hexdigest()
    assert (tmp_path / saved_asset.asset_name).read_bytes() == content


@pytest.mark.asyncio
async def test_database_content_unique_constraint_handles_upload_race(
    monkeypatch,
    tmp_path,
):
    store = FakeAssetStore(force_content_conflict=True)
    request, settings = _install_upload_fakes(
        monkeypatch,
        tmp_path,
        store,
    )

    response = await _call_upload(
        "concurrent-copy.pdf",
        b"same content uploaded concurrently",
        request,
        settings,
    )

    assert response.status_code == 409
    assert not list(tmp_path.glob("new_*"))


@pytest.mark.asyncio
async def test_bad_file_signature_is_rejected_with_415(monkeypatch, tmp_path):
    store = FakeAssetStore()
    request, settings = _install_upload_fakes(monkeypatch, tmp_path, store)

    def reject(self, filename, header):
        raise ValueError("The uploaded file is not a valid PDF file.")

    monkeypatch.setattr(
        data_routes.DataController, "validate_file_signature", reject
    )

    response = await _call_upload("x.pdf", b"hello", request, settings)

    assert response.status_code == 415
    assert store.assets == []


@pytest.mark.asyncio
async def test_invalid_utf8_after_header_is_rejected(monkeypatch, tmp_path):
    store = FakeAssetStore()
    request, settings = _install_upload_fakes(monkeypatch, tmp_path, store)

    response = await _call_upload(
        "x.txt",
        b"valid start" + b"\xff\xfe",
        request,
        settings,
    )

    assert response.status_code == 400
    assert json.loads(response.body) == {"signal": "file_upload_failed"}
    assert not list(tmp_path.glob("new_*"))
