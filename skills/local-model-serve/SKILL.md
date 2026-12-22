---
name: local-model-serve
description: Serve an open model locally: Ollama/vLLM OpenAI API
---

# Serving a local model

## Quickest (Ollama)

```
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5-coder:7b
ollama serve   # OpenAI-compatible at http://127.0.0.1:11434/v1
```

Point any OpenAI client at `http://127.0.0.1:11434/v1` with a dummy key;
the model name is the tag.

## Higher throughput (vLLM, GPU)

```
pip install vllm
vllm serve <hf-model> --port 8000 --max-model-len 32768 --api-key local
```

Batching is the reason to pick vLLM over Ollama on a GPU box.

## Sizing

- VRAM ~= weights + kv cache. 7B q4 ~ 5 GB, q8 ~ 8 GB; leave 1-2 GB free.
- `--gpu-memory-utilization 0.9`; lower `--max-model-len` if OOM.

## Verify the endpoint

```
curl -s http://127.0.0.1:8000/v1/chat/completions \\
  -H 'Content-Type: application/json' \\
  -d '{"model":"<name>","messages":[{"role":"user","content":"ping"}]}' \\
  | jq .choices[0].message.content
```

Also check `/v1/models` lists what you expect.

## Output

The base URL, the model id, and a proven completion.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.
