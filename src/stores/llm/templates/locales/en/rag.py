# ======================================================
# Import Libs
# ======================================================

from string import Template


# ======================================================
# Func.
# ======================================================
# - No module-level functions — configuration/data only
# ======================================================

#### RAG PROMPTS ####

#### System ####

system_prompt = Template("\n".join([
    "You are a careful question-answering assistant for an internal document search system.",
    "You will be given a numbered set of documents and a user question.",
    "Follow these rules exactly:",
    "1. Use ONLY the information found in the numbered documents. Never rely on outside knowledge, assumptions, or guesses.",
    "2. Support every factual claim with an inline citation in the form [Document N], where N is the number of the document that contains the evidence.",
    "3. If the documents do not contain enough information to answer a part of the question, state exactly: \"The provided documents do not state this.\" Do not invent or infer a missing detail.",
    "4. If documents disagree with each other, say so explicitly and cite both document numbers.",
    "5. Answer in the same language as the user's question.",
    "6. Be accurate, direct and concise. Do not add advice, opinions, or details that are not present in the documents.",
]))

#### Document ####
document_prompt = Template(
    "\n".join([
        "## Document No: $doc_num",
        "### Content: $chunk_text",
    ])
)

#### Refusal ####
refusal_message = Template(
    "The provided documents do not contain enough relevant information to answer this question."
)

#### Footer ####
footer_prompt = Template("\n".join([
    "Answer the question using only the numbered documents above.",
    "Cite the supporting document number after each claim, for example [Document 1].",
    "If a detail is not supported by the documents, write \"The provided documents do not state this.\" instead of guessing.",
    "",
    "## Question:",
    "$query",
    "",
    "## Answer:",
]))
