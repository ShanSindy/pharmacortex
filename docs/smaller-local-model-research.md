# Smaller local model research (task N)

Research only. **Nothing was downloaded, installed or run**; no model was evaluated. Retrieved 2026-12-21 through web search, then verified by reading the Ollama library/tag pages and the Hugging Face model pages named below in full (values in the verification table are quoted from those pages). Tags and sizes change; re-check the page immediately before anyone pulls a model.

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

## Verified identifiers, sizes, quantization, licenses (pages read 2026-12-21)
| Ollama tag | Download size | Parameters | Quantization | Context (as listed) | License on the tag page | Capability tags |
|---|---|---|---|---|---|---|
| gpt-oss:20b (= latest) | 14GB | 20.9B | MXFP4 | 128K | Apache License 2.0 | tools, thinking |
| qwen3:4b | 2.5GB | 4.02B | Q4_K_M | 256K | Apache License 2.0 | tools, thinking |
| qwen3:8b (= latest) | 5.2GB | 8.19B | Q4_K_M | 40K | Apache License 2.0 | tools, thinking |
| llama3.2:3b (= latest) | 2.0GB | 3.21B | Q4_K_M | 128K | Llama 3.2 Community License Agreement (custom, not Apache) | tools |
| llama3.2:1b | 1.3GB | 1.24B | Q8_0 | 128K | Llama 3.2 Community License Agreement | tools |
Other qwen3 tags listed (sizes from the library listing only): 0.6b 523MB, 1.7b 1.4GB, 14b 9.3GB, 30b 19GB, 32b 20GB, 235b 142GB. Hugging Face: openai/gpt-oss-20b is apache-2.0, "21B parameters with 3.6B active", MXFP4 post-training of the MoE weights, "run within 16GB of memory"; Qwen/Qwen3-4B and Qwen3-8B are apache-2.0; meta-llama/Llama-3.2-3B-Instruct is under the Llama 3.2 Community License and is gated (needs agreement and login). The 14GB Ollama download for gpt-oss:20b differs from the 12.8 GiB checkpoint in the model card (different packaging); the file sizes are download sizes, not runtime memory: VRAM at load depends on context length and KV cache and must be measured.
Caveats: context windows are the library listing's figures, not verified behaviour at this project's prompt sizes (a 256K listing for a 4B model should be treated sceptically until tested). A tools tag says the template supports tool calls, not that tool selection is accurate. The Llama licence carries use conditions that the owner should read before adoption.

## How a candidate would be judged (before any download)
Same acceptance bar as the current model, on this project's own checks, at a pinned model tag: (1) `evals/ai_eval.py` grounded-answer evaluation, all categories, with per-category denominators; (2) injection cases; (3) zero unverified answers shown as verified (the verifier is the gate, so a weaker model should lower the answered rate, not the safety); (4) latency within the 180 s deadline (`llm.MODEL_CALL_TIMEOUT_S`) on the target machine; (5) the guard corpus (`evals/assistant_guard/`) is model-independent and is not a model test. The fallback to the deterministic summary already bounds the harm from a weak model, so the question is the share of questions that still get an AI answer.

## Not done / needs the owner
Choosing, pulling or running any model (needs a download, which is not authorized here); re-confirming tags immediately before use; a hardware target for "smaller".
