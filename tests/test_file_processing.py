from types import SimpleNamespace
import pytest
import tasks.file_processing as fp
from controllers.ProcessController import Document, ProcessController

class _Task:
    def __init__(self):
        self.request = SimpleNamespace(id="task-1")
        self.states = []

    def update_state(self, state, meta=None):
        self.states.append((state, meta))


@pytest.fixture
def harness(monkeypatch):
    def _install(assets, engine_fails=False):
        state = SimpleNamespace(
            reset_collections=[], reset_chunks=[], inserted=[], staged=[],
            status_updates=[], disconnects=[], processed_assets=[],
        )

        class _Engine:
            async def dispose(self):
                if engine_fails:
                    raise RuntimeError("dispose failed")

        class _VectorDB:
            async def delete_collection(self, collection_name):
                state.reset_collections.append(collection_name)

            async def disconnect(self):
                state.disconnects.append(True)

        async def _setup_utils():
            return (
                _Engine(),
                object(),  # db_client
                object(),  # generation_client
                SimpleNamespace(embedding_size=1024),  # embedding_client
                _VectorDB(),
                object(),  # template_parser
            )

        monkeypatch.setattr(fp, "get_setup_utils", _setup_utils)
        monkeypatch.setattr(
            fp, "get_settings", lambda: SimpleNamespace(CELERY_TASK_TIME_LIMIT=600)
        )

        class _IdempotencyManager:
            def __init__(self, db_client, db_engine):
                pass

            async def claim_task(self, **kwargs):
                return (
                    SimpleNamespace(execution_id=1, status="PENDING", result=None),
                    True,
                )

            async def update_task_status(self, execution_id, status, result=None):
                state.status_updates.append((execution_id, status, result))

        monkeypatch.setattr(fp, "IdempotencyManager", _IdempotencyManager)

        class _ProjectModel:
            @classmethod
            async def create_instance(cls, db_client):
                return cls()

            async def get_project_or_create_one(self, project_id):
                return SimpleNamespace(project_id=project_id)

        monkeypatch.setattr(fp, "ProjectModel", _ProjectModel)

        class _NLPController:
            def __init__(self, **kwargs):
                pass

            def create_collection_name(self, project_id):
                return "vectors_1024_1"

        monkeypatch.setattr(fp, "NLPController", _NLPController)

        class _AssetModel:
            @classmethod
            async def create_instance(cls, db_client):
                return cls()

            async def get_all_project_assets(self, asset_project_id, asset_type):
                return assets

        monkeypatch.setattr(fp, "AssetModel", _AssetModel)

        class _ProcessController:
            def __init__(self, project_id):
                pass

            def get_file_content(self, file_id):
                if file_id == "bad.pdf":
                    raise ValueError("corrupt PDF")
                return object()

            def process_file_content(
                self,
                file_content,
                file_id,
                chunk_size,
                overlap_size,
                asset_metadata=None,
            ):
                state.processed_assets.append((file_id, asset_metadata))

                metadata = {"source": file_id}
                if isinstance(asset_metadata, dict):
                    metadata.update(asset_metadata)

                return [
                    SimpleNamespace(
                        page_content="text",
                        metadata=metadata,
                    )
                ]

        monkeypatch.setattr(fp, "ProcessController", _ProcessController)

        class _ChunkModel:
            @classmethod
            async def create_instance(cls, db_client):
                return cls()

            async def delete_chunks_by_project_id(self, project_id):
                state.reset_chunks.append(project_id)
                return 1

            async def insert_many_chunks(self, chunks):
                state.inserted.append(list(chunks))
                return len(chunks)
            async def insert_new_chunks(self, chunks):
                state.inserted.append(list(chunks))
                return {
                    "inserted": len(chunks),
                    "skipped_duplicates": 0,
                }
            async def insert_staged_chunks(self, chunks, batch_size=100):
                state.staged.append(list(chunks))
                return {
                    "inserted": len(chunks),
                    "skipped_duplicates": 0,
                }

        monkeypatch.setattr(fp, "ChunkModel", _ChunkModel)

        return state, _Task()

    return _install


@pytest.mark.asyncio
async def test_reset_is_all_or_nothing_when_a_file_fails(harness):
    """Safe reset (Task 3.4): a bad file must NOT stage chunks or touch active index."""
    state, task = harness(
        [
            SimpleNamespace(asset_id=1, asset_name="good.txt"),
            SimpleNamespace(asset_id=2, asset_name="bad.pdf"),
        ]
    )

    with pytest.raises(RuntimeError, match="could not be processed"):
        await fp._process_project_files(
            task, project_id=1, file_id=None, chunk_size=100, overlap_size=20, do_reset=1,
            index_batch_id="00000000-0000-0000-0000-000000000001",
        )

    # No staged insert, no destructive reset of active index/chunks.
    assert state.staged == []
    assert state.inserted == []
    assert state.reset_collections == []
    assert state.reset_chunks == []


@pytest.mark.asyncio
async def test_reset_stages_chunks_without_deleting_active_index(harness):
    state, task = harness([SimpleNamespace(asset_id=1, asset_name="good.txt")])

    result = await fp._process_project_files(
        task, project_id=1, file_id=None, chunk_size=100, overlap_size=20, do_reset=1,
        index_batch_id="00000000-0000-0000-0000-000000000001",
    )

    assert result["processed_files"] == 1
    assert result["inserted_chunks"] == 1
    assert result["skipped_files"] == []
    assert result["index_batch_id"] == "00000000-0000-0000-0000-000000000001"
    assert len(state.staged) == 1
    assert state.staged[0][0].chunk_batch_id is not None
    # Active index/chunks must NOT be deleted during staging.
    assert state.reset_collections == []
    assert state.reset_chunks == []
    assert state.inserted == []


@pytest.mark.asyncio
async def test_non_reset_inserts_normally(harness):
    state, task = harness([SimpleNamespace(asset_id=1, asset_name="good.txt")])

    result = await fp._process_project_files(
        task, project_id=1, file_id=None, chunk_size=100, overlap_size=20, do_reset=0,
    )

    assert result["inserted_chunks"] == 1
    assert len(state.inserted) == 1
    assert state.staged == []

@pytest.mark.asyncio
async def test_processing_passes_asset_config_to_chunk_metadata(harness):
    asset_config = {
        "doc_type": "policy",
        "effective_date": "2025-01-01",
        "language": "ar",
    }
    asset = SimpleNamespace(
        asset_id=1,
        asset_name="leave_policy.pdf",
        asset_config=asset_config,
    )

    state, task = harness([asset])

    result = await fp._process_project_files(
        task,
        project_id=1,
        file_id=None,
        chunk_size=100,
        overlap_size=20,
        do_reset=0,
    )

    assert result["processed_files"] == 1
    assert state.processed_assets == [
        ("leave_policy.pdf", asset_config)
    ]
    assert state.inserted[0][0].chunk_metadata == {
        "source": "leave_policy.pdf",
        **asset_config,
    }


@pytest.mark.asyncio
async def test_vector_disconnect_runs_even_if_engine_dispose_fails(harness):
    state, task = harness(
        [SimpleNamespace(asset_id=1, asset_name="good.txt")],
        engine_fails=True,
    )

    await fp._process_project_files(
        task, project_id=1, file_id=None, chunk_size=100, overlap_size=20, do_reset=0
    )

    assert state.disconnects == [True]



@pytest.fixture
def process_controller():
    return ProcessController(project_id="test-project")


def make_page(text, page=None):
    metadata = {}
    if page is not None:
        metadata["page"] = page

    return Document(
        page_content=text,
        metadata=metadata,
    )


def test_sentence_continuing_across_pages_stays_together(process_controller):
    pages = [
        make_page("The employee is entitled to", 1),
        make_page("annual leave each year.", 2),
    ]

    chunks = process_controller.process_file_content(
        pages,
        file_id="leave_policy.pdf",
        chunk_size=100,
        overlap_size=10,
    )

    assert len(chunks) == 1
    assert chunks[0].page_content == (
        "The employee is entitled to\n\nannual leave each year."
    )
    assert chunks[0].metadata["source"] == "leave_policy.pdf"
    assert chunks[0].metadata["page"] == 1
    assert chunks[0].metadata["page_end"] == 2
    assert chunks[0].metadata["page_refs"] == [1, 2]


def test_chunk_within_one_page_has_no_page_end(process_controller):
    pages = [
        make_page("First page content.", 1),
        make_page("Second page content.", 2),
    ]

    chunks = process_controller.process_file_content(
        pages,
        file_id="policy.pdf",
        chunk_size=21,
        overlap_size=0,
    )

    first_chunk = next(
        chunk for chunk in chunks
        if "First page content." in chunk.page_content
    )

    assert first_chunk.metadata["page"] == 1
    assert "page_end" not in first_chunk.metadata


def test_chunk_metadata_includes_asset_config_section_and_detected_language(
    process_controller,
):
    text = (
        "Eligibility\n"
        "يحق للموظف الحصول على الإجازة السنوية وفقًا لسياسة الشركة."
    )

    chunks = process_controller.process_file_content(
        file_content=[make_page(text, 1)],
        file_id="leave_policy.pdf",
        chunk_size=500,
        overlap_size=0,
        asset_metadata={
            "doc_type": "policy",
            "effective_date": "2025-01-01",
        },
    )

    assert len(chunks) == 1

    metadata = chunks[0].metadata
    assert metadata["source"] == "leave_policy.pdf"
    assert metadata["doc_type"] == "policy"
    assert metadata["effective_date"] == "2025-01-01"
    assert metadata["section"] == "Eligibility"
    assert metadata["language"] == "ar"
    assert metadata["page"] == 1

def test_chunk_metadata_includes_asset_config_section_and_detected_language(
    process_controller,
):
    text = (
        "Eligibility\n"
        "يحق للموظف الحصول على الإجازة السنوية وفقًا لسياسة الشركة."
    )

    chunks = process_controller.process_file_content(
        file_content=[make_page(text, 1)],
        file_id="leave_policy.pdf",
        chunk_size=500,
        overlap_size=0,
        asset_metadata={
            "doc_type": "policy",
            "effective_date": "2025-01-01",
        },
    )

    assert len(chunks) == 1

    metadata = chunks[0].metadata
    assert metadata["source"] == "leave_policy.pdf"
    assert metadata["doc_type"] == "policy"
    assert metadata["effective_date"] == "2025-01-01"
    assert metadata["section"] == "Eligibility"
    assert metadata["language"] == "ar"
    assert metadata["page"] == 1


def test_explicit_asset_language_overrides_detection(process_controller):
    text = "Eligibility\nيحق للموظف الحصول على الإجازة السنوية."

    chunks = process_controller.process_file_content(
        file_content=[make_page(text, 1)],
        file_id="leave_policy.pdf",
        chunk_size=500,
        overlap_size=0,
        asset_metadata={"language": "en"},
    )

    assert chunks[0].metadata["language"] == "en"

def test_one_page_pdf_preserves_page_metadata(process_controller):
    pages = [
        make_page("Employee attendance policy.", 1),
    ]

    chunks = process_controller.process_file_content(
        pages,
        file_id="attendance.pdf",
        chunk_size=100,
        overlap_size=10,
    )

    assert len(chunks) == 1
    assert chunks[0].page_content == "Employee attendance policy."
    assert chunks[0].metadata["page"] == 1
    assert "page_end" not in chunks[0].metadata
    assert chunks[0].metadata["page_refs"] == [1]


def test_empty_page_between_populated_pages(process_controller):
    pages = [
        make_page("First page text.", 1),
        make_page("", 2),
        make_page("Third page text.", 3),
    ]

    chunks = process_controller.process_file_content(
        pages,
        file_id="policy.pdf",
        chunk_size=100,
        overlap_size=0,
    )

    assert len(chunks) == 1
    assert chunks[0].page_content == "First page text.\n\nThird page text."
    assert chunks[0].metadata["page"] == 1
    assert chunks[0].metadata["page_end"] == 3


def test_empty_document_returns_empty_list(process_controller):
    pages = [
        make_page("", 1),
        make_page("   ", 2),
    ]

    chunks = process_controller.process_file_content(
        pages,
        file_id="empty.pdf",
    )

    assert chunks == []


def test_txt_without_page_metadata(process_controller):
    pages = [
        make_page("First paragraph."),
        make_page("Second paragraph."),
    ]

    chunks = process_controller.process_file_content(
        pages,
        file_id="policy.txt",
        chunk_size=100,
        overlap_size=10,
    )

    assert len(chunks) == 1
    assert "First paragraph." in chunks[0].page_content
    assert "Second paragraph." in chunks[0].page_content
    assert chunks[0].metadata["source"] == "policy.txt"
    assert "page" not in chunks[0].metadata
    assert "page_end" not in chunks[0].metadata


@pytest.mark.parametrize(
    "chunk_size, overlap_size",
    [
        (1, 0),
        (2, 0),
        (5, 2),
        (10, 9),
        (10, 20),
        (10, -1),
    ],
)
def test_small_chunk_sizes_and_overlap_are_safe(
    process_controller,
    chunk_size,
    overlap_size,
):
    text = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    spans = process_controller._split_text_spans(
        text,
        chunk_size,
        overlap_size,
    )

    assert spans
    assert all(start < end for start, end, _ in spans)
    assert all(chunk for _, _, chunk in spans)

    # Every returned span must refer to the original text.
    for start, end, chunk in spans:
        assert 0 <= start < end <= len(text)
        assert text[start:end].strip() == chunk

    # The splitting process must cover the complete source text.
    assert spans[0][0] == 0
    assert spans[-1][1] == len(text)


def test_split_text_spans_handles_empty_text(process_controller):
    assert process_controller._split_text_spans("", 100, 10) == []
    assert process_controller._split_text_spans(None, 100, 10) == []


def test_chunk_crossing_multiple_pages_has_correct_page_range(
    process_controller,
):
    pages = [
        make_page("First section.", 1),
        make_page("Second section.", 2),
        make_page("Third section.", 3),
    ]

    chunks = process_controller.process_file_content(
        pages,
        file_id="multi_page.pdf",
        chunk_size=100,
        overlap_size=0,
    )

    assert len(chunks) == 1
    assert chunks[0].metadata["page"] == 1
    assert chunks[0].metadata["page_end"] == 3
    assert chunks[0].metadata["page_refs"] == [1, 2, 3]



def test_splitter_keeps_heading_with_its_section(process_controller):
    text = (
        "Policy overview explains the purpose and scope of this employee handbook.\n\n"
        "ELIGIBILITY\n"
        "Employees must complete six months of service before applying for annual leave. "
        "Additional requirements apply."
    )

    spans = process_controller._split_text_spans(
        text, chunk_size=100, overlap_size=10
    )

    assert len(spans) >= 2
    assert "ELIGIBILITY" not in spans[0][2]
    assert spans[1][2].startswith("ELIGIBILITY")


def test_splitter_respects_numbered_policy_clauses(process_controller):
    text = (
        "1. Scope\n"
        "This policy explains the rules and responsibilities for all employees.\n"
        "2. Eligibility\n"
        "Employees must complete six months of service before applying."
    )

    spans = process_controller._split_text_spans(
        text, chunk_size=110, overlap_size=10
    )

    assert len(spans) >= 2
    assert "2. Eligibility" not in spans[0][2]
    assert spans[1][2].startswith("2. Eligibility")
