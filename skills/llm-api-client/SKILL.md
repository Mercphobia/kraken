---
name: llm-api-client
description: LLM API: chat, tools, streaming, embeddings, retry
---

# LLM API client

## Chat call

```python
from openai import OpenAI
client = OpenAI(base_url="https://api.example/v1", api_key=os.environ["KEY"])
r = client.chat.completions.create(
    model="model-id",
    messages=[{"role": "system", "content": "..."},
              {"role": "user", "content": "..."}],
    temperature=0.2,
)
print(r.choices[0].message.content)
```

- Tools: pass `tools=[{"type":"function","function":{"name":..,
  "parameters":<json schema>}}]`; loop: call model -> if `tool_calls`,
  run them, append `{"role":"tool","tool_call_id":...,"content":...}`,
  call again.
- Streaming: `for chunk in client.chat.completions.create(..., stream=True)`
  -> `chunk.choices[0].delta.content`; handle empty deltas.
- Structured output: JSON schema + `response_format`, or validate then
  retry with the validation error appended.
- Embeddings: `client.embeddings.create(model=..., input=texts)` ->
  vectors; store with the source text.

## Robustness

- Retry 429/5xx with exponential backoff + jitter, cap attempts; honor
  `Retry-After`; do not retry after partial stream output was emitted.
- Timeouts on every call; token budget per request; log usage from the
  response (`usage.prompt_tokens`).
- Keys from env, never in code or logs; base_url configurable.

## Output

A call that returns, a tool loop that completes, and cost per call.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.
