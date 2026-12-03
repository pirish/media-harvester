{{/*
Expand the name of the chart.
*/}}
{{- define "media-harvester.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "media-harvester.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "media-harvester.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "media-harvester.labels" -}}
helm.sh/chart: {{ include "media-harvester.chart" . }}
{{ include "media-harvester.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels for primary (`all` or `web`) workload
*/}}
{{- define "media-harvester.selectorLabels" -}}
app.kubernetes.io/name: {{ include "media-harvester.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Selector labels for split-role worker workload
*/}}
{{- define "media-harvester.workerSelectorLabels" -}}
{{ include "media-harvester.selectorLabels" . }}
app.kubernetes.io/component: worker
{{- end }}

{{/*
Selector labels for primary web/all workload
*/}}
{{- define "media-harvester.primarySelectorLabels" -}}
{{ include "media-harvester.selectorLabels" . }}
app.kubernetes.io/component: {{ include "media-harvester.primaryProcessRole" . }}
{{- end }}

{{/*
Create the name of the service account to use
*/}}
{{- define "media-harvester.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "media-harvester.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
Resolve image reference
*/}}
{{- define "media-harvester.image" -}}
{{- $tag := default .Chart.AppVersion .Values.image.tag -}}
{{- printf "%s:%s" .Values.image.repository $tag -}}
{{- end }}

{{/*
Determine primary Deployment process_role (`all`, `web`, or `worker`)
*/}}
{{- define "media-harvester.primaryProcessRole" -}}
{{- if and .Values.worker.enabled (eq .Values.config.processRole "all") (not .Values.worker.keepPrimaryAll) -}}
web
{{- else -}}
{{- .Values.config.processRole -}}
{{- end -}}
{{- end }}

{{/*
Whether a mounted config file ConfigMap is active (chart-managed OR user-provided)
*/}}
{{- define "media-harvester.hasMountedConfigMap" -}}
{{- if or .Values.configMap.existingConfigMap .Values.configMap.create -}}
true
{{- end -}}
{{- end }}

{{/*
Name of the mounted config file ConfigMap
*/}}
{{- define "media-harvester.mountedConfigMapName" -}}
{{- if .Values.configMap.existingConfigMap -}}
{{- .Values.configMap.existingConfigMap -}}
{{- else -}}
{{- printf "%s-config" (include "media-harvester.fullname" .) -}}
{{- end -}}
{{- end }}

{{/*
Key inside the mounted ConfigMap
*/}}
{{- define "media-harvester.mountedConfigMapKey" -}}
{{- if .Values.configMap.existingConfigMap -}}
{{- default "config.yaml" .Values.configMap.existingConfigMapKey -}}
{{- else -}}
config.yaml
{{- end -}}
{{- end }}

{{/*
Whether the chart should create a managed Secret
*/}}
{{- define "media-harvester.hasManagedSecret" -}}
{{- if and .Values.secret.create (not .Values.secret.existingSecret) -}}
{{- if or .Values.secret.databaseUrl .Values.secret.secretKey .Values.secret.adminUsername .Values.secret.adminPassword .Values.secret.authOidcClientSecret .Values.secret.pluginHttpProxyUrl .Values.secret.taskQueueRedisUrl .Values.secret.extraSecretEnv -}}
true
{{- end -}}
{{- end -}}
{{- end }}

{{/*
Name of the Secret injected into containers (user-provided or chart-managed)
*/}}
{{- define "media-harvester.secretName" -}}
{{- if .Values.secret.existingSecret -}}
{{- .Values.secret.existingSecret -}}
{{- else if include "media-harvester.hasManagedSecret" . -}}
{{- printf "%s-secret" (include "media-harvester.fullname" .) -}}
{{- end -}}
{{- end }}

{{/*
Health/readiness HTTP probe path honoring optional `config.baseUrl`
*/}}
{{- define "media-harvester.probePath" -}}
{{- $base := trimSuffix "/" (trimPrefix "/" (.Values.config.baseUrl | default "")) -}}
{{- if $base -}}
/{{ $base }}/healthz
{{- else -}}
/healthz
{{- end -}}
{{- end }}

{{/*
Readiness HTTP probe path honoring optional `config.baseUrl`
*/}}
{{- define "media-harvester.readinessProbePath" -}}
{{- $base := trimSuffix "/" (trimPrefix "/" (.Values.config.baseUrl | default "")) -}}
{{- if $base -}}
/{{ $base }}/readyz
{{- else -}}
/readyz
{{- end -}}
{{- end }}

{{/*
Shared envFrom block (user env ConfigMap + Secret + extraEnvFrom)
*/}}
{{- define "media-harvester.envFrom" -}}
{{- if .Values.configMap.existingEnvConfigMap }}
- configMapRef:
    name: {{ .Values.configMap.existingEnvConfigMap }}
{{- end }}
{{- $secretName := include "media-harvester.secretName" . }}
{{- if $secretName }}
- secretRef:
    name: {{ $secretName }}
{{- end }}
{{- with .Values.extraEnvFrom }}
{{ toYaml . }}
{{- end }}
{{- end }}

{{/*
Shared volumes block (ConfigMap + data PVC + plugins PVC + mediaVolumes + extraVolumes)
*/}}
{{- define "media-harvester.volumes" -}}
{{- if include "media-harvester.hasMountedConfigMap" . }}
- name: config
  configMap:
    name: {{ include "media-harvester.mountedConfigMapName" . }}
{{- end }}
{{- if .Values.persistence.data.enabled }}
- name: data
  persistentVolumeClaim:
    claimName: {{ default (printf "%s-data" (include "media-harvester.fullname" .)) .Values.persistence.data.existingClaim }}
{{- else }}
- name: data
  emptyDir: {}
{{- end }}
{{- if .Values.persistence.plugins.enabled }}
- name: plugins
  persistentVolumeClaim:
    claimName: {{ default (printf "%s-plugins" (include "media-harvester.fullname" .)) .Values.persistence.plugins.existingClaim }}
{{- end }}
{{- range $name, $vol := .Values.persistence.mediaVolumes }}
{{- if ne $vol.enabled false }}
- name: media-{{ $name }}
  persistentVolumeClaim:
    claimName: {{ default (printf "%s-media-%s" (include "media-harvester.fullname" $) $name) $vol.existingClaim }}
{{- end }}
{{- end }}
{{- with .Values.extraVolumes }}
{{ toYaml . }}
{{- end }}
{{- end }}

{{/*
Shared volumeMounts block
*/}}
{{- define "media-harvester.volumeMounts" -}}
{{- if include "media-harvester.hasMountedConfigMap" . }}
- name: config
  mountPath: {{ .Values.configMap.mountPath }}
  readOnly: true
{{- end }}
- name: data
  mountPath: {{ .Values.config.dataDir }}
  {{- if .Values.persistence.data.subPath }}
  subPath: {{ .Values.persistence.data.subPath }}
  {{- end }}
{{- if .Values.persistence.plugins.enabled }}
- name: plugins
  mountPath: {{ default (default "/data/plugins" .Values.config.plugins.dir) .Values.persistence.plugins.mountPath }}
  {{- if .Values.persistence.plugins.subPath }}
  subPath: {{ .Values.persistence.plugins.subPath }}
  {{- end }}
{{- end }}
{{- range $name, $vol := .Values.persistence.mediaVolumes }}
{{- if ne $vol.enabled false }}
- name: media-{{ $name }}
  mountPath: {{ $vol.mountPath }}
  {{- if $vol.subPath }}
  subPath: {{ $vol.subPath }}
  {{- end }}
  {{- if $vol.readOnly }}
  readOnly: true
  {{- end }}
{{- end }}
{{- end }}
{{- with .Values.extraVolumeMounts }}
{{ toYaml . }}
{{- end }}
{{- end }}
