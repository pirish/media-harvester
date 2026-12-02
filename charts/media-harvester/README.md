# Media Harvester Helm Chart

Deploy **Media Harvester** on Kubernetes in any composable topology:

1. **Single-domain dedicated instance** (e.g., Music-only, TV-only, Movies-only, Audiobooks-only)
2. **Combined multi-media instance** (`movies,audiobooks,tv,music,books`)
3. **Scale-out split `web` + `worker` fleet** backed by PostgreSQL (with optional per-instance schema isolation) and HPA/PDB

---

## Quick Install

```bash
# Install from OCI registry (GHCR)
helm install media-harvester oci://ghcr.io/<owner>/charts/media-harvester \
  --namespace media --create-namespace

# Or install directly from this repository
helm install media-harvester ./charts/media-harvester \
  --namespace media --create-namespace
```

---

## Configuration Modes (Values File OR User-Provided ConfigMap)

Every `InstanceConfig` (`HARVESTER_*`) setting can be supplied through **values.yaml**, a **user-provided YAML/TOML ConfigMap**, a **user-provided `HARVESTER_*` environment ConfigMap**, or any combination (following Media Harvester's precedence: `CLI > Environment > Config File > Defaults`).

### Mode 1: Configure Everything via `values.yaml` (Default)

```yaml
config:
  instanceId: "music-prod"
  instanceName: "Music Harvester"
  enabledMediaTypes:
    - music
  auth:
    mode: "oidc"
    rbacEnabled: true
    oidc:
      issuerUrl: "https://auth.example.com"
      clientId: "media-harvester"
      roleMappings:
        music-admins:
          role: admin
        music-curators:
          role: curator
          allowed_media_types: ["music"]

secret:
  existingSecret: "media-harvester-secrets"

persistence:
  mediaVolumes:
    media:
      existingClaim: "shared-media-pvc"
      mountPath: "/media"
```

### Mode 2: User-Provided YAML/TOML ConfigMap

Create a ConfigMap containing `config.yaml` (or `config.toml`):

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: my-harvester-config
data:
  config.yaml: |
    instance_id: fleet-tv
    instance_name: TV Harvester
    enabled_media_types: [tv]
    auth_mode: forms
    log_format: json
```

Reference it in Helm values:

```yaml
configMap:
  create: false
  existingConfigMap: "my-harvester-config"
  existingConfigMapKey: "config.yaml"
```

### Mode 3: User-Provided `HARVESTER_*` Environment Variable ConfigMap

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: my-harvester-env
data:
  HARVESTER_ENABLED_MEDIA_TYPES: "movies,tv,music"
  HARVESTER_AUTH_MODE: "external"
  HARVESTER_AUTH_EXTERNAL_HEADER: "Remote-User"
  HARVESTER_LOG_FORMAT: "json"
```

```yaml
configMap:
  create: false
  existingEnvConfigMap: "my-harvester-env"
```

### Mode 4: Split `web` + `worker` PostgreSQL Deployment

```yaml
replicaCount: 2
config:
  enabledMediaTypes: [movies, audiobooks, tv, music]
  dbSchema: "harvester_prod"
  dbAutoMigrate: false
secret:
  existingSecret: "harvester-postgres-secret" # contains HARVESTER_DATABASE_URL & HARVESTER_SECRET_KEY
migrationJob:
  enabled: true
worker:
  enabled: true
  replicaCount: 2
  autoscaling:
    enabled: true
    minReplicas: 2
    maxReplicas: 6
autoscaling:
  enabled: true
  minReplicas: 2
  maxReplicas: 6
podDisruptionBudget:
  enabled: true
  minAvailable: 1
```
