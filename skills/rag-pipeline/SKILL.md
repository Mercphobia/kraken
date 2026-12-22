---
name: rag-pipeline
description: RAG: chunk, embed, vector store, rerank, eval
---

# RAG pipeline

## Steps

1. Ingest: parse (PDF -> text with layout, HTML -> markdown), clean,
   keep metadata (source, url, date, heading path).
2. Chunk: 300-800 tokens with 10-20% overlap; split on headings then
   sentences; attach the heading path to every chunk.
3. Embed: an embedding model (via API or local `sentence-transformers`);
   batch the calls; cache by content hash.
4. Store: pgvector / sqlite-vec / chroma; index with cosine; keep the
   raw text and metadata next to the vector.
5. Retrieve: top-k (k=20) by vector; optional keyword/BM25 union;
   rerank with a cross-encoder to the top 5.
6. Generate: prompt = instructions + numbered chunks + question; require
   citations `[1]`; refuse when the chunks do not answer.

## Tuning

- Bad answers: check retrieval first -- log which docs were returned
  for failing questions; increase overlap, add hybrid search, rerank.
- Chunk size experiment: measure on a fixed 20-question eval set.
- Cache query embeddings for repeated questions; cap context tokens.

## Eval

- Small golden set (question, expected answer/source); measure
  hit@k for retrieval and exact/LLM-judge score for answers; run on
  every prompt or chunking change.

## Output

The index, a working query function, and eval numbers before/after.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
