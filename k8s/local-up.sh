#!/usr/bin/env bash
# Build and deploy to a local kind cluster. Never touches other contexts.
set -euo pipefail
cd "$(dirname "$0")/.."

cluster=portfolio
kube=(kubectl --context "kind-$cluster")

if ! kind get clusters 2>/dev/null | grep -qx "$cluster"; then
  kind create cluster --name "$cluster" --wait 120s
fi

docker build -t slotbook:local .
kind load docker-image slotbook:local --name "$cluster"

"${kube[@]}" apply -f k8s/namespace.yaml
kube+=(-n slotbook)

has_secret() { [[ -n "$("${kube[@]}" get secret "$1" --ignore-not-found -o name)" ]]; }
has_secret slotbook || "${kube[@]}" create secret generic slotbook \
  --from-literal=django-secret-key="$(openssl rand -hex 32)"
has_secret slotbook-db || "${kube[@]}" create secret generic slotbook-db \
  --from-literal=POSTGRES_DB=slotbook \
  --from-literal=POSTGRES_USER=slotbook \
  --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 24)"

"${kube[@]}" apply -f k8s/postgres.yaml
"${kube[@]}" rollout status statefulset/postgres --timeout=180s

"${kube[@]}" delete job slotbook-migrate --ignore-not-found
"${kube[@]}" apply -f k8s/migrate-job.yaml
if ! "${kube[@]}" wait --for=condition=complete job/slotbook-migrate --timeout=120s; then
  "${kube[@]}" logs job/slotbook-migrate || true
  exit 1
fi

"${kube[@]}" apply -k k8s
# The tag does not change between builds, so restart to pick up the new image.
"${kube[@]}" rollout restart deployment/slotbook
"${kube[@]}" rollout status deployment/slotbook --timeout=120s

echo "Open it with:"
echo "  kubectl --context kind-$cluster -n slotbook port-forward service/slotbook 8085:80"
