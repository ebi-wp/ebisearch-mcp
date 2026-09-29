{{/* Name used for all resources, e.g. "ebisearch-mcp". */}}
{{- define "ebisearch-mcp.name" -}}
{{- .Chart.Name | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/* Labels that identify this app's pods. */}}
{{- define "ebisearch-mcp.selectorLabels" -}}
app.kubernetes.io/name: {{ include "ebisearch-mcp.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/* Standard labels for every resource. */}}
{{- define "ebisearch-mcp.labels" -}}
{{ include "ebisearch-mcp.selectorLabels" . }}
app.kubernetes.io/version: {{ .Values.image.tag | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end }}
