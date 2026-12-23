---
name: observability
description: Logs, metrics, traces: OTEL, RED/USE, alerts that work
---

# Observability for a service

## Three signals, three questions

- Logs: "what happened to this one request" -> structured JSON lines with a
  request_id and user_id, levels that mean something (error = someone must act).
- Metrics: "is it healthy right now, and trending" -> RED for request paths
  (Rate, Errors, Duration) and USE for resources (Utilisation, Saturation,
  Errors). Histograms for latency, not averages.
- Traces: "where did the time go across services" -> OpenTelemetry spans with
  the same trace_id propagated through HTTP headers (W3C `traceparent`) and
  queue messages.

## Wiring OpenTelemetry (Python)

```python
from opentelemetry import trace, metrics
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

trace.set_tracer_provider(TracerProvider())
trace.get_tracer_provider().add_span_processor(
    BatchSpanProcessor(OTLPSpanExporter(endpoint="http://collector:4318/v1/traces"))
)
tracer = trace.get_tracer(__name__)
```

- Auto-instrument HTTP/DB clients first (`opentelemetry-instrument`), then add
  manual spans around the business step with attributes (order_id, plan).
- Attach trace_id and span_id to every log line (context filter).

## Alerts that people keep

- One alert per symptom, not per cause: error rate > 2% for 5m, p95 latency >
  1s for 10m, queue depth rising for 15m.
- Every alert has a runbook link, an owner, and a severity that maps to a
  response (page vs ticket).
- Avoid alerts on raw CPU without saturation context; use SLO burn rate.

## Output

The metrics exposed (/metrics or OTLP), a sample trace with spans, one dashboard
row per SLO, and the alert rules file with thresholds and runbook links.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.
