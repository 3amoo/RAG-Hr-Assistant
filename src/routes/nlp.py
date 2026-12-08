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
import time
from helpers.broker import BROKER_UNAVAILABLE_ERRORS, broker_unavailable_response
from helpers.audit import audit_answer_event
import uuid
from models.ProjectIndexGenerationModel import ProjectIndexGenerationModel
from models.ProjectIndexRunModel import ProjectIndexRunModel
from datetime import datetime, timezone
from models.DepartmentModel import DepartmentModel
from models.ConversationModel import ConversationModel
from models.DepartmentModel import DepartmentModel
from routes.schemes.nlp import AnswerRequest, PushRequest, SearchRequest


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

    if int(push_request.do_reset or 0) == 1:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": (
                    "A full project reset must use the process-and-push workflow."
                )
            },
        )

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

    department_model = await DepartmentModel.create_instance(
        db_client=request.app.db_client
    )
    if not await department_model.is_department_assignable(search_request.department_id):
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": "The selected department is missing or inactive."},
        )

    results = await nlp_controller.search_vector_db_collection(
        project=project,
        text=search_request.text,
        limit=search_request.limit,
        generation_id=str(active_generation_id),
        department_id=search_request.department_id,
        language=search_request.language,
        doc_type=search_request.doc_type,
        as_of=(
            search_request.as_of.isoformat()
            if search_request.as_of is not None
            else None
        ),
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
async def answer_rag(
    request: Request,
    project_id: int,
    search_request: AnswerRequest,
):
    project_model = await ProjectModel.create_instance(
        db_client=request.app.db_client
    )
    project = await project_model.get_project_or_create_one(project_id=project_id)

    department_model = await DepartmentModel.create_instance(
        db_client=request.app.db_client
    )
    if not await department_model.is_department_assignable(
        search_request.department_id
    ):
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": "The selected department is missing or inactive."},
        )

    active_generation_id = project.active_generation_id
    if not active_generation_id:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"signal": ResponseSignal.NO_ACTIVE_INDEX_GENERATION.value},
        )

    conversation_model = await ConversationModel.create_instance(
        db_client=request.app.db_client
    )

    conversation = None
    history = []
    if search_request.conversation_id is None:
        # Defer creation until a completed turn is ready to save so an upstream
        # failure on the first request does not leave an empty conversation.
        history = []
    else:
        conversation = await conversation_model.get_conversation(
            conversation_id=search_request.conversation_id,
            project_id=project.project_id,
        )
        if conversation is None:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content={"detail": "Conversation not found for this project."},
            )
        if conversation.department_id != search_request.department_id:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "detail": "A conversation cannot change department. Start a new conversation."
                },
            )
        history = await conversation_model.get_recent_messages(
            conversation_id=conversation.conversation_id,
            limit=8,
        )

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser,
    )

    started_at = time.perf_counter()
    result = await nlp_controller.answer_rag_question(
        project=project,
        query=search_request.text,
        limit=search_request.limit,
        generation_id=str(active_generation_id),
        department_id=search_request.department_id,
        conversation_history=history,
        language=search_request.language,
        doc_type=search_request.doc_type,
        as_of=(
            search_request.as_of.isoformat()
            if search_request.as_of is not None
            else None
        ),
    )

    audit_answer_event(
        request,
        project_id=project.project_id,
        department_id=search_request.department_id,
        conversation_id=conversation.conversation_id if conversation is not None else None,
        generation_id=active_generation_id,
        result=result,
        latency_ms=(time.perf_counter() - started_at) * 1000,
    )

    if result.upstream_error:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={
                "signal": ResponseSignal.RAG_ANSWER_ERROR.value,
                "answer": "",
                "citations": [],
                "low_confidence": None,
                "upstream_error": result.upstream_error,
                "conversation_id": (
                    str(conversation.conversation_id) if conversation is not None else None
                ),
            },
        )

    # Save completed answers and refusals. Do not save upstream failures.
    if conversation is None:
        conversation = await conversation_model.create_conversation_with_turn(
            project_id=project.project_id,
            department_id=search_request.department_id,
            user_text=search_request.text,
            assistant_text=result.answer,
        )
    else:
        await conversation_model.append_turn(
            conversation_id=conversation.conversation_id,
            user_text=search_request.text,
            assistant_text=result.answer,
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
            "citations": [item.model_dump() for item in result.citations],
            "low_confidence": result.low_confidence,
            "confidence_reason": result.confidence_reason,
            "answer_status": result.answer_status,
            "upstream_error": None,
            "conversation_id": str(conversation.conversation_id),
        }
    )
