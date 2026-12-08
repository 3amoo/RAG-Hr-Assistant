# ======================================================
# Import Libs
# ======================================================

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from fastapi.responses import JSONResponse
from helpers.broker import BROKER_UNAVAILABLE_ERRORS, broker_unavailable_response
import os
from helpers.config import get_settings, Settings
from helpers.auth import verify_api_key
from controllers import DataController, ProjectController
import aiofiles
from models import ResponseSignal
import logging
from .schemes.data import ProcessRequest
from models.ProjectModel import ProjectModel
from models.AssetModel import AssetModel
from models.db_schemes import Asset
from models.enums.AssetTypeEnum import AssetTypeEnum
from tasks.file_processing import process_project_files
from tasks.process_workflow import process_and_push_workflow
import uuid
from models.ProjectIndexGenerationModel import ProjectIndexGenerationModel
from models.ProjectIndexRunModel import ProjectIndexRunModel
from datetime import date, datetime, timezone
from sqlalchemy.exc import IntegrityError
from models.DepartmentModel import DepartmentModel
import hashlib
import codecs




logger = logging.getLogger('uvicorn.error')

# ======================================================
# Func.
# ======================================================
# - upload_data — validate and store uploaded files
# - process_endpoint — queue document processing for a project
# - process_and_push_endpoint — queue chained process-and-index workflow
# ======================================================

async def _calculate_file_sha256(file_path: str, read_bytes: int) -> str:
    digest = hashlib.sha256()

    async with aiofiles.open(file_path, "rb") as source:
        while chunk := await source.read(read_bytes):
            digest.update(chunk)

    return digest.hexdigest()


async def _backfill_project_asset_hashes(
    asset_model,
    project_id: int,
    project_dir_path: str,
    read_bytes: int,
):
    """Hash older project files that predate the content-hash column."""
    assets = await asset_model.get_all_project_assets(
        asset_project_id=project_id,
        asset_type=AssetTypeEnum.FILE.value,
    )

    for asset in sorted(assets, key=lambda item: item.asset_id):
        if getattr(asset, "asset_content_sha256", None):
            continue

        existing_path = os.path.join(project_dir_path, asset.asset_name)

        if not os.path.isfile(existing_path):
            logger.warning(
                "Cannot hash existing asset %s because its file is missing",
                asset.asset_id,
            )
            continue

        content_sha256 = await _calculate_file_sha256(
            existing_path,
            read_bytes,
        )

        await asset_model.set_asset_content_sha256(
            asset_id=asset.asset_id,
            content_sha256=content_sha256,
        )


data_router = APIRouter(
    prefix="/api/v1/data",
    tags=["api_v1", "data"],
    dependencies=[Depends(verify_api_key)],
)


@data_router.get("/departments")
async def get_departments(request: Request):
    department_model = await DepartmentModel.create_instance(
        db_client=request.app.db_client
    )
    departments = await department_model.get_active_departments()
    return {
        "departments": [
            {
                "department_id": item.department_id,
                "name": item.name,
            }
            for item in departments
        ]
    }
@data_router.post("/upload/{project_id}")
async def upload_data(
    request: Request,
    project_id: int,
    file: UploadFile = File(...),
    department_id: int | None = Form(default=None),
    is_general: bool = Form(default=False),
    doc_type: str | None = Form(default=None, max_length=100),
    effective_date: date | None = Form(default=None),
    language: str = Form(default="auto"),
    app_settings: Settings = Depends(get_settings),
):
        
    # Validate before any database or filesystem side effects.
    data_controller = DataController()

    is_valid, result_signal = data_controller.validate_uploaded_file(file=file)

    if not is_valid:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "signal": result_signal
            }
        )

    header = await file.read(2048)
    await file.seek(0)
    try:
        data_controller.validate_file_signature(
            filename=file.filename,
            header=header,
        )
    except ValueError as exc:
        return JSONResponse(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            content={"detail": str(exc)},
        )

    project_model = await ProjectModel.create_instance(
        db_client=request.app.db_client
    )

    project = await project_model.get_project_or_create_one(
        project_id=project_id
    )


    project_dir_path = ProjectController().get_project_path(project_id=project_id)
    asset_model = await AssetModel.create_instance(
        db_client=request.app.db_client
    )
    asset_name_key = data_controller.get_asset_name_key(file.filename)
    existing_asset = await asset_model.get_asset_by_name_key(
        asset_project_id=project.project_id,
        asset_name_key=asset_name_key,
    )
    if existing_asset is not None:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": "A file with this name already exists in this project."},
        )

    if is_general and department_id is not None:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": "A General document cannot have a department_id."},
        )

    if not is_general and department_id is None:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": "Choose a department or mark the document as General."},
        )

    if department_id is not None:
        department_model = await DepartmentModel.create_instance(
            db_client=request.app.db_client
        )
        if not await department_model.is_department_assignable(department_id):
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                content={"detail": "The selected department is missing or inactive."},
            )


    language = (language or "auto").strip().lower()

    if language not in {"auto", "ar", "en"}:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": "Language must be auto, ar, or en."},
        )

    asset_config = {}

    if doc_type and doc_type.strip():
        asset_config["doc_type"] = doc_type.strip()

    if effective_date is not None:
        asset_config["effective_date"] = effective_date.isoformat()

    if language != "auto":
        asset_config["language"] = language


    file_path, file_id = data_controller.generate_unique_filepath(
        orig_file_name=file.filename,
        project_id=project_id
    )

    temp_path = f"{file_path}.uploading"
    max_bytes = app_settings.FILE_MAX_SIZE * data_controller.size_scale
    digest = hashlib.sha256()


    is_text_upload = file_path.lower().endswith(".txt")
    utf8_decoder = codecs.getincrementaldecoder("utf-8-sig")()

    try:
        written = 0

        async with aiofiles.open(temp_path, "wb") as f:
            while chunk := await file.read(app_settings.FILE_UPLOAD_READ_BYTES):
                written += len(chunk)

                if written > max_bytes:
                    raise ValueError(
                        "uploaded file exceeds the configured size limit"
                    )

                if is_text_upload:
                    utf8_decoder.decode(chunk, final=False)  # raises on bad UTF-8

                digest.update(chunk)
                await f.write(chunk)

        if is_text_upload:
            utf8_decoder.decode(b"", final=True)

        content_sha256 = digest.hexdigest()
    except Exception as e:
        if os.path.exists(temp_path):
            os.remove(temp_path)

        logger.error("Error while uploading file: %s", e)

        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"signal": ResponseSignal.FILE_UPLOAD_FAILED.value},
        )


    # Populate hashes for older assets before checking the new upload.
    try:
        await _backfill_project_asset_hashes(
            asset_model=asset_model,
            project_id=project.project_id,
            project_dir_path=project_dir_path,
            read_bytes=app_settings.FILE_UPLOAD_READ_BYTES,
        )

        duplicate_content = await asset_model.get_asset_by_content_sha256(
            asset_project_id=project.project_id,
            content_sha256=content_sha256,
        )

        if duplicate_content is not None:
            if os.path.exists(temp_path):
                os.remove(temp_path)

            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "detail": (
                        "A file with identical content already exists "
                        "in this project."
                    )
                },
            )

        os.replace(temp_path, file_path)

    except Exception as e:
        if os.path.exists(temp_path):
            os.remove(temp_path)

        logger.exception("Error while checking uploaded file content: %s", e)

        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"signal": ResponseSignal.FILE_UPLOAD_FAILED.value},
        )

    # store the assets into the database
    try:

        asset_resource = Asset(
            asset_project_id=project.project_id,
            asset_type=AssetTypeEnum.FILE.value,
            asset_name=file_id,
            asset_name_key=asset_name_key,
            asset_size=os.path.getsize(file_path),
            department_id=department_id,
            is_general=is_general,
            asset_config=asset_config or None,
            asset_content_sha256=content_sha256,
        )

        asset_record = await asset_model.create_asset(asset=asset_resource)
    except IntegrityError as exc:
        constraint_name = (
            getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            or getattr(exc.orig, "constraint_name", None)
        )

        if os.path.exists(file_path):
            os.remove(file_path)


        if constraint_name == "uq_assets_project_content_sha256":
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "detail": (
                        "A file with identical content already exists "
                        "in this project."
                    )
                },
            )


        if constraint_name == "uq_assets_project_name_key":
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "detail": "A file with this name already exists in this project."
                },
            )

        logger.exception(
            "Database integrity error while storing asset metadata"
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"signal": ResponseSignal.FILE_UPLOAD_FAILED.value},
        )
    except Exception as e:
        if os.path.exists(file_path):
            os.remove(file_path)
        logger.error(f"Error while storing asset metadata: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "signal": ResponseSignal.FILE_UPLOAD_FAILED.value
            }
        )
    return JSONResponse(
            content={
                "signal": ResponseSignal.FILE_UPLOAD_SUCCESS.value,
                # file_id is the stored asset name, which is what the process
                # endpoints expect. asset_id is the numeric database id.
                "file_id": asset_record.asset_name,
                "asset_id": asset_record.asset_id,
            }
        )


@data_router.post("/process/{project_id}")
async def process_endpoint(request: Request, project_id: int, process_request: ProcessRequest):

    chunk_size = process_request.chunk_size
    overlap_size = process_request.overlap_size
    do_reset = process_request.do_reset

    if int(process_request.do_reset or 0) == 1:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": "A full reset must use the process-and-push workflow."
            },
        )

    try:
        task = process_project_files.delay(
            project_id=project_id,
            file_id=process_request.file_id,
            chunk_size=chunk_size,
            overlap_size=overlap_size,
            do_reset=do_reset,
        )
    except BROKER_UNAVAILABLE_ERRORS as error:
        return broker_unavailable_response(error)

    return JSONResponse(
        content={
            "signal": ResponseSignal.PROCESSING_SUCCESS.value,
            "task_id": task.id
        }
    )

@data_router.post("/process-and-push/{project_id}")
async def process_and_push_endpoint(request: Request, project_id: int, process_request: ProcessRequest):

    chunk_size = process_request.chunk_size
    overlap_size = process_request.overlap_size
    do_reset = process_request.do_reset
    index_batch_id = str(uuid.uuid4()) if int(do_reset or 0) == 1 else None
    project_model = await ProjectModel.create_instance(db_client=request.app.db_client)
    project = await project_model.get_project_or_create_one(project_id=project_id)

    generation_model = await ProjectIndexGenerationModel.create_instance(db_client=request.app.db_client)
    run_model = await ProjectIndexRunModel.create_instance(db_client=request.app.db_client)

    run_id = uuid.uuid4()
    run, generation, created, conflict = await run_model.create_run_with_new_generation(
        run_id=run_id,
        project_id=project.project_id,
        do_reset=process_request.do_reset,
        task_args={
            "project_id": project.project_id,
            "file_id": process_request.file_id,
            "chunk_size": chunk_size,
            "overlap_size": overlap_size,
            "do_reset": do_reset,
            "index_batch_id": index_batch_id,
        },
    )

    if conflict:
        return JSONResponse(status_code=409, content={
            "signal": ResponseSignal.INDEXING_RUN_CONFLICT.value,
            "detail": "An indexing run is already active for this project.",
        })


    try:
        workflow_task = process_and_push_workflow.delay(
            project_id=project.project_id,
            file_id=process_request.file_id,
            chunk_size=chunk_size,
            overlap_size=overlap_size,
            do_reset=do_reset,
            run_id=str(run.run_id),
            generation_id=str(generation.generation_id),
            index_batch_id=index_batch_id,
        )
    except BROKER_UNAVAILABLE_ERRORS as error:
        await run_model.fail_run(run.run_id, error=str(error), result={"signal": "broker_unavailable"})
        await generation_model.set_status(
            generation.generation_id, "FAILED", completed_at=datetime.now(timezone.utc)
        )

        return broker_unavailable_response(error)

    return JSONResponse(
        content={
            "signal": ResponseSignal.PROCESS_AND_PUSH_WORKFLOW_READY.value,
            "workflow_task_id": workflow_task.id,
            "run_id": str(run.run_id),
            "generation_id": str(generation.generation_id),
            "index_batch_id": index_batch_id,
        }
    )
