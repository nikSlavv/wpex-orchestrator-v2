# Secret Management

## Panoramica

I secret sono gestiti con Kustomize + file `.env` locali.
**Mai commitare `secrets.env` nel repository.**

## Ambienti

| Ambiente | Path | Deploy |
|----------|------|--------|
| Locale | `k8s/overlays/local/secrets.env` | `kubectl apply -k k8s/overlays/local/` |
| Remoto | `k8s/overlays/remote/secrets.env` | `kubectl apply -k k8s/overlays/remote/` |

## Rotazione Secret

1. Modifica `secrets.env` nell'ambiente interessato
2. Riapplica: `kubectl apply -k <overlay>`
3. Riavvia i pod: `kubectl rollout restart deployment -n wpex`

## Backup

I secret vivono solo sul cluster. Per backup:

```bash
kubectl get secret wpex-secrets -n wpex -o yaml > backup-secrets.yaml
```
⚠️  Questo file contiene secret in chiaro (base64) - proteggilo!

---

### **Transizione a Produzione (Futura)**

Quando andrai in produzione, potrai migrare a:

| Tool | Quando migrare |
|------|----------------|
| **Sealed Secrets** | Se vuoi commitare secret criptati |
| **External Secrets** | Se usi AWS Secrets Manager / GCP Secret Manager |
| **HashiCorp Vault** | Se hai bisogno di rotazione automatica, audit, policy complesse |

Kustomize rimane compatibile con tutti questi approcci.
