# ======================================================
# Import Libs
# ======================================================

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from helpers.auth import verify_api_key
from routes.schemes.nlp import PushRequest, SearchRequest
from models.ProjectModel import ProjectModel
from controllers import NLPController
from models import ResponseSignal
from tasks.data_indexing import index_data_content
from helpers.broker import BROKER_UNAVAILABLE_ERRORS, broker_unavailable_response
import uuid
from models.ProjectIndexGenerationModel import ProjectIndexGenerationModel
from models.ProjectIndexRunModel import ProjectIndexRunModel
from datetime import datetime, timezone

# ======================================================
# Func.
# ======================================================
# - index_project — queue vector indexing for a project
# - get_project_index_info — return collection info for a project
# - search_index — run semantic search over a project index
# - answer_rag — answer a question with grounded citations
# ======================================================


nlp_router = APIRouter(
    prefix="/api/v1/nlp",
    tags=["api_v1", "nlp"],
    dependencies=[Depends(verify_api_key)],
)
@nlp_router.post("/index/push/{project_id}")
async def index_project(request: Request, project_id: int, push_request: PushRequest):

    project_model = await ProjectModel.create_instance(
        db_client=request.app.db_client
    )
    project = await project_model.get_project_or_create_one(project_id=project_id)

    generation_model = await ProjectIndexGenerationModel.create_instance(
        db_client=request.app.db_client
    )
    run_model = await ProjectIndexRunModel.create_instance(
        db_client=request.app.db_client
    )

    run_id = uuid.uuid4()
    run, generation, created, conflict = await run_model.create_run_with_new_generation(
        run_id=run_id,
        project_id=project.project_id,
        do_reset=push_request.do_reset,
        task_args={
            "project_id": project.project_id,
            "do_reset": push_request.do_reset,
        },
    )

    if conflict:
        return JSONResponse(status_code=409, content={
            "signal": ResponseSignal.INDEXING_RUN_CONFLICT.value,
            "detail": "An indexing run is already active for this project.",
        })


    try:
        task = index_data_content.delay(
            project_id=project.project_id,
            do_reset=push_request.do_reset,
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
            "signal": ResponseSignal.DATA_PUSH_TASK_READY.value,
            "task_id": task.id,
            "run_id": str(run.run_id),
            "generation_id": str(generation.generation_id),
        }
    )

@nlp_router.get("/index/info/{project_id}")
async def get_project_index_info(request: Request, project_id: int):
    
    project_model = await ProjectModel.create_instance(
        db_client=request.app.db_client
    )

    project = await project_model.get_project_or_create_one(
        project_id=project_id
    )

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser,
    )

    active_generation_id = project.active_generation_id
    if not active_generation_id:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"signal": ResponseSignal.NO_ACTIVE_INDEX_GENERATION.value},
        )


    collection_info = await nlp_controller.get_vector_db_collection_info(
        project=project,
        generation_id=str(active_generation_id),
    )

    return JSONResponse(
        content={
            "signal": ResponseSignal.VECTORDB_COLLECTION_RETRIEVED.value,
            "collection_info": collection_info
        }
    )

@nlp_router.post("/index/search/{project_id}")
async def search_index(request: Request, project_id: int, search_request: SearchRequest):
    
    project_model = await ProjectModel.create_instance(
        db_client=request.app.db_client
    )

    project = await project_model.get_project_or_create_one(
        project_id=project_id
    )

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser,
    )
    active_generation_id = project.active_generation_id
    if not active_generation_id:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"signal": ResponseSignal.NO_ACTIVE_INDEX_GENERATION.value},
        )

    
    results = await nlp_controller.search_vector_db_collection(
        project=project,
        text=search_request.text,
        limit=search_request.limit,
        generation_id=str(active_generation_id),
    )

    if results is None:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"signal": ResponseSignal.VECTORDB_SEARCH_ERROR.value},
        )

    if not results:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"signal": ResponseSignal.VECTORDB_SEARCH_ERROR.value},
        )
    
    return JSONResponse(
        content={
            "signal": ResponseSignal.VECTORDB_SEARCH_SUCCESS.value,
            "results": [ result.model_dump() for result in results ]
        }
    )

@nlp_router.post("/index/answer/{project_id}")
async def answer_rag(request: Request, project_id: int, search_request: SearchRequest):
    
    project_model = await ProjectModel.create_instance(
        db_client=request.app.db_client
    )

    project = await project_model.get_project_or_create_one(
        project_id=project_id
    )

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser,
    )
    active_generation_id = project.active_generation_id
    if not active_generation_id:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"signal": ResponseSignal.NO_ACTIVE_INDEX_GENERATION.value},
        )

    result = await nlp_controller.answer_rag_question(
        project=project,
        query=search_request.text,
        limit=search_request.limit,
        generation_id=str(active_generation_id),
    )

    if result.upstream_error:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={
                "signal": ResponseSignal.RAG_ANSWER_ERROR.value,
                "answer": result.answer,
                "citations": [],
                "low_confidence": False,
                "upstream_error": result.upstream_error,
            },
        )

    signal = (
        ResponseSignal.RAG_ANSWER_REFUSED.value
        if result.low_confidence
        else ResponseSignal.RAG_ANSWER_SUCCESS.value
    )

    return JSONResponse(
        content={
            "signal": signal,
            "answer": result.answer,
            "citations": [citation.model_dump() for citation in result.citations],
            "low_confidence": result.low_confidence,
            "upstream_error": result.upstream_error,
        }
    )