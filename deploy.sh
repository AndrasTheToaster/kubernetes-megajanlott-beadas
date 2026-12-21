#!/usr/bin/env bash
set -euo pipefail

RELEASE_NAME="webapp"
NAMESPACE="n45rwt"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHART_DIR="${SCRIPT_DIR}/helm/n45rwthw"

if ! command -v helm >/dev/null 2>&1; then
  echo "Hiba: A Helm nincs telepitve." >&2
  exit 1
fi

if helm status "${RELEASE_NAME}" -n "${NAMESPACE}" >/dev/null 2>&1; then
  echo "Meglevo release (${RELEASE_NAME}) frissitese a(z) ${NAMESPACE} nevterben..."
else
  echo "Uj release (${RELEASE_NAME}) telepitese a(z) ${NAMESPACE} nevterbe..."
fi

helm upgrade --install "${RELEASE_NAME}" "${CHART_DIR}" \
  --namespace "${NAMESPACE}" \
  --create-namespace

echo ""
echo "Helm release allapota:"
helm status "${RELEASE_NAME}" -n "${NAMESPACE}"
