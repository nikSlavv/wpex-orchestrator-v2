#!/bin/bash
set -e
# Muoviamoci nella root del progetto indipendentemente da dove viene lanciato lo script
cd "$(dirname "$0")/.."


echo "==> 1. Rimozione risorse Kubernetes tramite Kustomize"
sudo k3s kubectl delete -k k8s/overlays/local/ --ignore-not-found=true

echo "==> 2. Rimozione namespace 'wpex' (SALTATA per preservare PVC e velocità)"
# sudo k3s kubectl delete namespace wpex --ignore-not-found=true


echo "==> 3. Pulizia immagini dal runtime containerd di k3s"
sudo k3s ctr images remove docker.io/library/wpex-backend:local 2>/dev/null || true
sudo k3s ctr images remove docker.io/library/wpex-frontend:local 2>/dev/null || true

echo "==> 4. Spegnimento del servizio K3s"
sudo systemctl stop k3s

echo "=========================================================="
echo "✅ Infrastruttura K3s spenta e pulita."
echo "=========================================================="
