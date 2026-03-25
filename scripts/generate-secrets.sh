#!/bin/bash
set -e

ENVIRONMENT=${1:-local}
SECRETS_DIR="k8s/overlays/${ENVIRONMENT}"

if [ ! -f "${SECRETS_DIR}/secrets.env" ]; then
    echo "❌ secrets.env non trovato in ${SECRETS_DIR}"
    echo "Creo un template..."
    cat > "${SECRETS_DIR}/secrets.env" << 'EOF'
db_password=CHANGE_ME
db_encryption_key=CHANGE_ME
jwt_secret=CHANGE_ME
EOF
    echo "✅ Template creato. Modificalo prima di continuare."
    exit 1
fi

echo "==> Generazione secret per ambiente: ${ENVIRONMENT}"
kubectl apply -k "${SECRETS_DIR}" --dry-run=client -o yaml > "k8s/secrets/${ENVIRONMENT}-secrets.yaml"

echo "✅ Secret generati in k8s/secrets/${ENVIRONMENT}-secrets.yaml"
echo ""
echo "Per applicare al cluster:"
echo "  kubectl apply -k ${SECRETS_DIR}"
