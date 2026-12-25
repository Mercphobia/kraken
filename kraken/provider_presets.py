"""Provider presets: the Hermes roster in Kraken's three wires.

Kraken speaks OpenAI chat/completions, Anthropic Messages and the OpenAI
Responses wire. A preset is
just the base_url / api_key_env / kind triple those catalogs agree on, so a
[providers.<name>] table can say `preset = "openrouter"` and only add its
model (plus whatever it wants to override). No keys live here: only the
name of the environment variable that holds one.

Hermes providers whose wire is neither of the two (AWS Bedrock Converse,
Codex responses, Vertex, Azure Foundry, Meta AI, the OpenAI Codex backend)
are listed in UNSUPPORTED with the reason instead of being dropped silently;
`kraken providers presets` prints them under the table.
"""

from __future__ import annotations

PRESETS: dict[str, dict[str, object]] = {
    # -- first party / direct APIs -----------------------------------------
    "openai": {"base_url": "https://api.openai.com/v1", "api_key_env": "OPENAI_API_KEY", "kind": "openai"},
    "anthropic": {"base_url": "https://api.anthropic.com", "api_key_env": "ANTHROPIC_API_KEY", "kind": "anthropic"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "api_key_env": "GEMINI_API_KEY", "kind": "openai"},
    "deepseek": {"base_url": "https://api.deepseek.com/v1", "api_key_env": "DEEPSEEK_API_KEY", "kind": "openai"},
    "xai": {"base_url": "https://api.x.ai/v1", "api_key_env": "XAI_API_KEY", "kind": "openai"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "api_key_env": "GROQ_API_KEY", "kind": "openai"},
    "perplexity": {"base_url": "https://api.perplexity.ai", "api_key_env": "PERPLEXITY_API_KEY", "kind": "openai"},
    # Hermes signs in to the Portal with a device code; `kraken auth login nous`.
    "nous": {"base_url": "https://inference-api.nousresearch.com/v1", "api_key_env": "NOUS_API_KEY", "kind": "openai", "auth": "oauth"},
    # Device-code logins: `kraken auth login muse` / `kraken auth login kiro`.
    # muse mints a 24h key from the Meta account token; the Responses wire.
    "muse": {"base_url": "https://api.meta.ai/v1", "api_key_env": "META_API_KEY", "kind": "responses", "auth": "oauth", "headers": ["x-api-version: 1.0.0"], "model": "muse-spark-1.3", "models": ["muse-spark-1.3", "muse-spark-1.1", "muse-wonder-1.0"]},
    # kiro's runtime speaks the Responses wire with origin + profileArn added.
    "kiro": {"base_url": "https://runtime.us-east-1.kiro.dev/v1", "api_key_env": "KIRO_API_KEY", "kind": "responses", "auth": "oauth", "model": "claude-sonnet-4.5", "models": ["claude-sonnet-4.5", "claude-sonnet-4.6", "claude-opus-4.5", "claude-sonnet-5", "auto"]},
    "actual": {"base_url": "https://api.actual.inc/v1", "api_key_env": "ACTUAL_API_KEY", "kind": "openai"},
    "xiaomi": {"base_url": "https://api.xiaomimimo.com/v1", "api_key_env": "XIAOMI_API_KEY", "kind": "openai"},
    # -- aggregators and gateways ------------------------------------------
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "api_key_env": "OPENROUTER_API_KEY", "kind": "openai"},
    "ai-gateway": {"base_url": "https://ai-gateway.vercel.sh/v1", "api_key_env": "AI_GATEWAY_API_KEY", "kind": "openai"},
    "kilocode": {"base_url": "https://api.kilo.ai/api/gateway", "api_key_env": "KILOCODE_API_KEY", "kind": "openai"},
    "opencode-zen": {"base_url": "https://opencode.ai/zen/v1", "api_key_env": "OPENCODE_ZEN_API_KEY", "kind": "openai"},
    "opencode-go": {"base_url": "https://opencode.ai/zen/go/v1", "api_key_env": "OPENCODE_GO_API_KEY", "kind": "openai"},
    "commandcode": {"base_url": "https://api.commandcode.ai/provider/v1", "api_key_env": "COMMANDCODE_API_KEY", "kind": "openai"},
    "qwen-oauth": {"base_url": "https://portal.qwen.ai/v1", "api_key_env": "QWEN_API_KEY", "kind": "openai"},
    # -- regional clouds ----------------------------------------------------
    "alibaba": {"base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "api_key_env": "DASHSCOPE_API_KEY", "kind": "openai"},
    "alibaba-coding-plan": {"base_url": "https://coding-intl.dashscope.aliyuncs.com/v1", "api_key_env": "ALIBABA_CODING_PLAN_API_KEY", "kind": "openai"},
    "tencent-tokenhub": {"base_url": "https://tokenhub.tencentmaas.com/v1", "api_key_env": "TOKENHUB_API_KEY", "kind": "openai"},
    "tencent-tokenplan": {"base_url": "https://api.lkeap.cloud.tencent.com/plan/anthropic", "api_key_env": "TOKENPLAN_API_KEY", "kind": "anthropic"},
    "zai": {"base_url": "https://api.z.ai/api/paas/v4", "api_key_env": "GLM_API_KEY", "kind": "openai"},
    "kimi-coding": {"base_url": "https://api.moonshot.ai/v1", "api_key_env": "KIMI_API_KEY", "kind": "openai"},
    "kimi-coding-cn": {"base_url": "https://api.moonshot.cn/v1", "api_key_env": "KIMI_CN_API_KEY", "kind": "openai"},
    "minimax": {"base_url": "https://api.minimax.io/anthropic", "api_key_env": "MINIMAX_API_KEY", "kind": "anthropic"},
    "minimax-cn": {"base_url": "https://api.minimaxi.com/anthropic", "api_key_env": "MINIMAX_CN_API_KEY", "kind": "anthropic"},
    # -- hosted inference ---------------------------------------------------
    "fireworks": {"base_url": "https://api.fireworks.ai/inference/v1", "api_key_env": "FIREWORKS_API_KEY", "kind": "openai"},
    "deepinfra": {"base_url": "https://api.deepinfra.com/v1/openai", "api_key_env": "DEEPINFRA_API_KEY", "kind": "openai"},
    "novita": {"base_url": "https://api.novita.ai/openai/v1", "api_key_env": "NOVITA_API_KEY", "kind": "openai"},
    "nebius": {"base_url": "https://api.tokenfactory.nebius.com/v1", "api_key_env": "NEBIUS_API_KEY", "kind": "openai"},
    "nvidia": {"base_url": "https://integrate.api.nvidia.com/v1", "api_key_env": "NVIDIA_API_KEY", "kind": "openai"},
    "huggingface": {"base_url": "https://router.huggingface.co/v1", "api_key_env": "HF_TOKEN", "kind": "openai"},
    "arcee": {"base_url": "https://api.arcee.ai/api/v1", "api_key_env": "ARCEEAI_API_KEY", "kind": "openai"},
    "gmi": {"base_url": "https://api.gmi-serving.com/v1", "api_key_env": "GMI_API_KEY", "kind": "openai"},
    "stepfun": {"base_url": "https://api.stepfun.ai/step_plan/v1", "api_key_env": "STEPFUN_API_KEY", "kind": "openai"},
    "upstage": {"base_url": "https://api.upstage.ai/v1", "api_key_env": "UPSTAGE_API_KEY", "kind": "openai"},
    "ollama-cloud": {"base_url": "https://ollama.com/v1", "api_key_env": "OLLAMA_API_KEY", "kind": "openai"},
    # -- local servers ------------------------------------------------------
    "ollama": {"base_url": "http://127.0.0.1:11434/v1", "api_key_env": "OLLAMA_API_KEY", "kind": "openai"},
    "lmstudio": {"base_url": "http://127.0.0.1:1234/v1", "api_key_env": "LM_API_KEY", "kind": "openai"},
    "vllm": {"base_url": "http://127.0.0.1:8000/v1", "api_key_env": "VLLM_API_KEY", "kind": "openai"},
    "llamacpp": {"base_url": "http://127.0.0.1:8080/v1", "api_key_env": "LLAMACPP_API_KEY", "kind": "openai"},
}

# Hermes providers Kraken cannot dial with the two wires it speaks. Listed so
# `providers presets` can say why they are absent.
UNSUPPORTED: dict[str, str] = {
    "bedrock": "AWS Bedrock Converse wire (SigV4); use an OpenAI-compatible gateway in front",
    "vertex": "Google Vertex AI (service account, per-project URL)",
    "azure-foundry": "Azure OpenAI URL is per resource; set base_url explicitly on a custom table",
    "openai-codex": "ChatGPT Codex backend wire (needs the account OAuth, not added)",
    "router": "Hermes internal router, no public endpoint",
}


def preset_for(name: str) -> dict[str, object] | None:
    return PRESETS.get(name)


def preset_rows() -> list[dict[str, str]]:
    """Stable rows for `kraken providers presets`: name, kind, base_url, key."""
    return [
        {
            "name": name,
            "kind": str(entry["kind"]),
            "base_url": str(entry["base_url"]),
            "api_key_env": str(entry["api_key_env"]),
            "model": str(entry.get("model", "")),
        }
        for name, entry in sorted(PRESETS.items())
    ]


__all__ = ["PRESETS", "UNSUPPORTED", "preset_for", "preset_rows"]
