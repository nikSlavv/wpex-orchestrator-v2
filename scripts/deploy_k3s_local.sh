
#!/bin/bash
set -e
# Muoviamoci nella root del progetto indipendentemente da dove viene lanciato lo script
cd "$(dirname "$0")/.."


echo "==> 0. Avvio del servizio K3s"
sudo systemctl start k3s
# Attesa minima per l'API server
until sudo k3s kubectl get nodes &> /dev/null; do
  echo "In attesa che K3s sia pronto..."
  sleep 2
done


echo "==> 1. Costruzione immagini Docker locali"
docker build -t wpex-backend:local ./backend
docker build -t wpex-frontend:local ./frontend

echo "==> 2. Caricamento immagini in k3s containerd"
# Questo è fondamentale perché k3s ha il suo runtime container e non vede le immagini di Docker altrimenti
docker save wpex-backend:local | sudo k3s ctr images import -
docker save wpex-frontend:local | sudo k3s ctr images import -

echo "==> 3. Deploy nel cluster k3s tramite Kustomize"
sudo k3s kubectl create namespace wpex 2>/dev/null || true
sudo k3s kubectl apply -k k8s/overlays/local/

echo "=========================================================="
echo "✅ Architettura inviata a k3s via Kustomize."
echo "I pod si stanno avviando. Puoi osservarli con:"
echo "sudo k3s kubectl get pods -n wpex -w"
echo ""
echo "Quando frontend e backend sarano 'Running', vai su:"
echo "http://localhost/ (Ingress Traefik su porta 80)"
echo "=========================================================="

