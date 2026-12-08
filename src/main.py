# ======================================================
# Import Libs
# ======================================================

import warnings

# openai 1.75 imports pydantic.v1, whose compatibility shim warns on Python
# 3.14+. The API calls used here work fine; silence only that upstream warning
# so a normal uvicorn start stays readable.
warnings.filterwarnings(
    "ignore",
    message="Core Pydantic V1 functionality isn't compatible with Python 3.14 or greater.",
    category=UserWarning,
)

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from routes import base, data, nlp
from helpers.config import get_settings
from helpers.request_id import RequestIdMiddleware
from stores.llm.LLMProviderFactory import LLMProviderFactory
from stores.vectordb.providers.PGVectorProvider import PGVectorProvider
from stores.llm.templates.template_parser import TemplateParser
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# Import metrics setup
from utils.metrics import setup_metrics

from sqlalchemy.engine import URL


# ======================================================
# Func.
# ======================================================
# - startup_span — wire database, providers and vector store on startup
# - shutdown_span — dispose database and vector store connections
# - health — unauthenticated liveness probe for local monitors
# - root — redirect the root path to the local UI
# ======================================================

app = FastAPI()
app.add_middleware(RequestIdMiddleware)

# Setup Prometheus metrics
setup_metrics(app, metrics_path=get_settings().METRICS_PATH)

async def startup_span():
    settings = get_settings()

    postgres_conn = URL.create(
        drivername="postgresql+asyncpg",
        username=settings.POSTGRES_USERNAME,
        password=settings.POSTGRES_PASSWORD,
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        database=settings.POSTGRES_MAIN_DATABASE,
    ).render_as_string(hide_password=False)

    app.db_engine = create_async_engine(postgres_conn)

    app.db_client = sessionmaker(
        app.db_engine, class_=AsyncSession, expire_on_commit=False
    )

    llm_provider_factory = LLMProviderFactory(settings)

    # generation client
    app.generation_client = llm_provider_factory.create(provider=settings.GENERATION_BACKEND)
    app.generation_client.set_generation_model(model_id=settings.GENERATION_MODEL_ID)

    # embedding client
    app.embedding_client = llm_provider_factory.create(provider=settings.EMBEDDING_BACKEND)
    app.embedding_client.set_embedding_model(model_id=settings.EMBEDDING_MODEL_ID,
                                                    embedding_size=settings.EMBEDDING_MODEL_SIZE)
    
    # vector db client
    app.vectordb_client = PGVectorProvider(
        db_client=app.db_client,
        distance_method=settings.VECTOR_DB_DISTANCE_METHOD,
        default_vector_size=settings.EMBEDDING_MODEL_SIZE,
        index_threshold=settings.VECTOR_DB_PGVEC_INDEX_THRESHOLD,
        hnsw_ef_search=settings.VECTOR_DB_PGVEC_HNSW_EF_SEARCH,
        hybrid_search_enabled=settings.HYBRID_SEARCH_ENABLED,
        hybrid_candidate_limit=settings.HYBRID_SEARCH_CANDIDATE_LIMIT,
        rrf_k=settings.HYBRID_RRF_K,
    )
    await app.vectordb_client.connect()

    app.template_parser = TemplateParser(
        language=settings.PRIMARY_LANG,
        default_language=settings.DEFAULT_LANG,
    )


async def shutdown_span():
    await app.db_engine.dispose()
    await app.vectordb_client.disconnect()

app.on_event("startup")(startup_span)
app.on_event("shutdown")(shutdown_span)

app.include_router(base.base_router)
app.include_router(data.data_router)
app.include_router(nlp.nlp_router)

# Local UI (plain HTML/JS, no build step). The page itself is public; API
# calls still require the configured X-API-Key.
ui_dir = Path(__file__).resolve().parent / "ui"
app.mount("/ui", StaticFiles(directory=ui_dir, html=True), name="ui")


@app.get("/health", include_in_schema=False)
def health():
    """Unauthenticated liveness probe for local monitors and proxies."""
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/ui/")
