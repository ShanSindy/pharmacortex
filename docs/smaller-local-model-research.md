# Smaller local model research (task N)

Research only. **Nothing was downloaded, installed or run**; no model was evaluated. Retrieved 2026-12-21 through web search of official pages; search snippets were used, not full page reads, so every tag and size below must be re-checked on the linked page before anyone pulls a model.

## Current model and why a smaller one is of interest
`PHARMACORTEX_MODEL` defaults to `gpt-oss:20b` (`src/pharmacortex/llm.py`). Its model card lists 20.9B total and 3.6B active parameters (mixture of experts, MXFP4 weights), a 12.8 GiB checkpoint, and says it runs within 16 GB of memory ([OpenAI model card](https://cdn.openai.com/pdf/419b6906-9da6-406c-a19d-1bb078ac7637/oai_gpt-oss_model_card.pdf), [Hugging Face page](https://huggingface.co/openai/gpt-oss-20b); license Apache-2.0 per the page header). In this project's own measurement (`docs/runtime-evaluation.md`) it peaked near 14 GB of VRAM; a 16 GB-class machine is therefore the floor for the current default.

## Candidates that Ollama's own library tags for tool calling
The assistant needs structured tool calls, so only models advertised for tools are relevant ([Ollama tool-calling docs](https://docs.ollama.com/capabilities/tool-calling), [library](https://ollama.com/library)).
| Family | Sizes listed | Tool tag | Note |
|---|---|---|---|
| qwen3 | 0.6b, 1.7b, 4b, 8b, 14b, 30b, 32b, 235b | tools, thinking | the docs' own tool example model; the 4b-8b sizes are the plausible low-memory range |
| llama3.2 | 1b, 3b | tools ([llama3.2:3b](https://ollama.com/library/llama3.2:3b)) | very small; weakest expected on multi-step tool use |
| gemma3 | 270m-27b | no tools tag seen | would need a third-party tool variant; not considered |
A community comparison ([small-models](https://github.com/attogram/small-models)) reports mixed tool-use results at the smallest sizes (for example qwen3:0.6b failing a tool-usage check); it is a community source and is not evidence for this project.

## How a candidate would be judged (before any download)
Same acceptance bar as the current model, on this project's own checks, at a pinned model tag: (1) `evals/ai_eval.py` grounded-answer evaluation, all categories, with per-category denominators; (2) injection cases; (3) zero unverified answers shown as verified (the verifier is the gate, so a weaker model should lower the answered rate, not the safety); (4) latency within the 180 s deadline (`llm.MODEL_CALL_TIMEOUT_S`) on the target machine; (5) the guard corpus (`evals/assistant_guard/`) is model-independent and is not a model test. The fallback to the deterministic summary already bounds the harm from a weak model, so the question is the share of questions that still get an AI answer.

## Not done / needs the owner
Choosing, pulling or running any model (needs a download, which is not authorized here); confirming current tags and sizes on the live pages; a hardware target for "smaller".
