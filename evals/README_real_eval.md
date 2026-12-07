# Real-pipeline evaluation corpus (NileBridge)

## Important status

This is a **synthetic test corpus**. NileBridge Digital Services, its policies, dates,
benefits, and reference answers are fictional. The filename `golden_real.json` follows
the implementation guide's naming convention; "real" refers to exercising the actual
embedding, PostgreSQL/pgvector, and generation pipeline, not to real employer data or
legal policy.

Do not present this corpus as Egyptian law or as a real employer handbook.

## Files

- `golden_real.json` — 98 question cases: 49 English and 49 Arabic.
- `data/nilebridge_hr_handbook_en.txt` — English-only policy corpus.
- `data/nilebridge_hr_handbook_ar.txt` — Arabic-only policy corpus.

The two corpus files contain policy sections HR-00 through HR-26. Section HR-27
(reference Q&A) was deliberately excluded from the documents to be indexed. The
reference Q&A is used only to construct gold questions and answers; indexing it would
leak expected answers into retrieval context.

The separately uploaded Northstar handbook was not mixed into this dataset because it
describes a different fictional employer with different rules.

## Dataset contents

- 41 bilingual question pairs transcribed from NileBridge HR-27, reviewed against
  their cited policy section(s).
- 8 additional bilingual unanswerable questions written from explicit policy limits
  or missing details in HR-07, HR-11, HR-13, HR-22, and HR-02/HR-09.
- 49 cases per language, 98 language-specific questions total.
- Evidence references use stable document IDs and policy section IDs, not database
  chunk IDs. `page` values are intentionally absent because the supplied source is TXT
  and contains no reliable page numbering.

Some supplied reference answers in HR-27 contained details not stated in HR-00..HR-26.
Those answers were narrowed to the policy text before being used as expected answers.
In particular, the corrections concern cases 02, 04, 13, 16, 17, 26, 30, 31, 35,
and 39. The question/answer files remain traceable to the original Case number.

## Add to the application

Copy the files into the repository while preserving these paths:

```text
evals/
  golden_real.json
  README_real_eval.md
  data/
    nilebridge_hr_handbook_en.txt
    nilebridge_hr_handbook_ar.txt
```

Upload **only** the two `.txt` corpus documents into a dedicated test project. Give both
documents the same test department or explicit General scope so English and Arabic
questions are evaluated against the same visible corpus. Do not upload `golden_real.json`
or `HR-27` reference answers as knowledge documents.

After upload, process and index both files through the normal application workflow.
Record the source asset IDs and active generation ID in the real-evaluation run metadata.
The dataset's `document_id` values are stable logical source identifiers; the runner will
need a mapping from each logical ID to the corresponding uploaded asset/source metadata.

## Before trusting metrics

1. Confirm the ingested chunks retain the policy section identifier (HR-00..HR-26) in
   metadata. If the current ingestion pipeline does not preserve it, implement/test the
   metadata extraction task before measuring section-level Recall@K.
2. Map retrieved chunk metadata to `document_id` and `section_id`; do not substitute
   unstable database chunk IDs in the checked-in golden dataset.
3. For answerable cases, compare answer facts and language with `reference_answer`.
4. For unanswerable cases, check that the model does not invent the requested detail
   and clearly states the limitation.
5. Report retrieval metrics separately from human-reviewed answer correctness and
   semantic citation support. A citation ID being present in retrieved context is not
   proof that it supports the generated claim.
6. Keep this synthetic dataset separate from any future real, approved HR dataset.
