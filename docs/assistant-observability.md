# Assistant observability (local, text-free)

`src/pharmacortex/assistant_metrics.py` keeps in-process counters and fixed-bucket duration histograms for assistant questions, read at `GET /assistant/metrics` (admin only).

Recorded: questions by outcome (`answered`, `answered_after_repair`, `answered_from_records`, `unsupported_form`, `needs_clarification`, `guard_refused`, `disabled`, `busy`, `model_failed`, `deadline`, `verification_failed`, `error`); fallback rate;
tool calls attempted, executed and rejected, rejections by class (`not_whitelisted`, `invalid_arguments`, `malformed`, `budget_exhausted`, `deadline`, `other`); durations (total,
queue wait for the generation gate, model, tools) as counts, sums and buckets (0.1 to 120 s). Runtime availability appears as the `model_failed` and `deadline` shares.

Never recorded: question text, model output, tool arguments or results, usernames, medication or location identifiers, credentials, free-form error text. Every label comes from a
closed set; unknown values map to `other`, so series count cannot grow with traffic or input (`tests/test_assistant_metrics.py` checks this with secret-bearing questions, outputs and error text).
Nothing is transmitted; data are per process and reset on restart. A failure inside the metrics never changes an answer. The existing `audit_log` rows for `assistant.ask` are unchanged.

Limits: no per-user or per-medication breakdown by design; model time is total run time minus measured tool time (tool time is in-memory and tiny, so model time dominates); metrics from several
server processes are not merged; no alerting.
