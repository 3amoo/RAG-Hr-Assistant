# ======================================================
# Import Libs
# ======================================================

from fastapi import APIRouter, Depends, Request, UploadFile, status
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
from datetime import datetime, timezone

logger = logging.getLogger('uvicorn.error')

# ======================================================
# Func.
# ======================================================
# - upload_data — validate and store uploaded files
# - process_endpoint — queue document processing for a project
# - process_and_push_endpoint — queue chained process-and-index workflow
# ======================================================




data_router = APIRouter(
    prefix="/api/v1/data",
    tags=["api_v1", "data"],
    dependencies=[Depends(verify_api_key)],
)

@data_router.post("/upload/{project_id}")
async def upload_data(request: Request, project_id: int, file: UploadFile,
                      app_settings: Settings = Depends(get_settings)):
        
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

    project_model = await ProjectModel.create_instance(
        db_client=request.app.db_client
    )

    project = await project_model.get_project_or_create_one(
        project_id=project_id
    )

    project_dir_path = ProjectController().get_project_path(project_id=project_id)
    file_path, file_id = data_controller.generate_unique_filepath(
        orig_file_name=file.filename,
        project_id=project_id
    )

    temp_path = f"{file_path}.uploading"
    max_bytes = app_settings.FILE_MAX_SIZE * data_controller.size_scale

    try:
        written = 0
        async with aiofiles.open(temp_path, "wb") as f:
            while chunk := await file.read(app_settings.FILE_DEFAULT_CHUNK_SIZE):
                written += len(chunk)
                if written > max_bytes:
                    raise ValueError("uploaded file exceeds the configured size limit")
                await f.write(chunk)
        os.replace(temp_path, file_path)
    except Exception as e:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        logger.error(f"Error while uploading file: {e}")

        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "signal": ResponseSignal.FILE_UPLOAD_FAILED.value
            }
        )

    # store the assets into the database
    try:
        asset_model = await AssetModel.create_instance(
            db_client=request.app.db_client
        )

        asset_resource = Asset(
            asset_project_id=project.project_id,
            asset_type=AssetTypeEnum.FILE.value,
            asset_name=file_id,
            asset_size=os.path.getsize(file_path)
        )

        asset_record = await asset_model.create_asset(asset=asset_resource)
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
        }
    )