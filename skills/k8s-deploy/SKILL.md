---
name: k8s-deploy
description: K8s: manifests, helm, rollout, debug pods, logs
---

# Kubernetes deploy

## Manifests

- Deployment: image tag fixed, `resources` requests/limits,
  `readinessProbe`/`livenessProbe`, `securityContext: runAsNonRoot`,
  `env` from a Secret (`envFrom: [{secretRef: {name: app}}]`).
- Service (ClusterIP) + Ingress (host, path, TLS secret); ConfigMap for
  non-secret config; Secret via `kubectl create secret generic app
  --from-literal=KEY=val --dry-run=client -o yaml`.
- Keep a kustomize `kustomization.yaml` (base + overlays per env).

## Helm

- `helm create app`, edit `values.yaml`, `helm upgrade --install app . -f
  values-prod.yaml -n prod`; `helm rollback app 1` goes back.

## Run and debug

- `kubectl apply -f .`; `kubectl rollout status deploy/app`;
  `kubectl rollout undo deploy/app`; `kubectl -n prod get pods -w`.
- Logs: `kubectl logs -l app=app --tail=100 -f`; previous crash:
  `--previous`.
- Shell: `kubectl exec -it pod -- sh`; ephemeral debug container:
  `kubectl debug -it pod --image=nicolaka/netshoot`.
- Why pending: `kubectl describe pod` (events), quota, node affinity.

## Output

Pods ready, ingress reachable, and one log line from the app.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
