{{- define "pod" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
fsGroup: 10001
seccompProfile: { type: RuntimeDefault }
{{- end }}
{{- define "container" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities: { drop: [ALL] }
{{- end }}
{{- define "lab.env" -}}
- { name: LAB_ENV, value: production }
- { name: LAB_PUBLIC_URL, value: "https://{{ .Values.host }}" }
- { name: LAB_TRUST_PROXY, value: "true" }
- { name: LAB_METRICS_PORT, value: "9100" }
- { name: LAB_OFFLINE, value: {{ .Values.offline.enabled | quote }} }
{{- if .Values.azure.enabled }}
- { name: LAB_DATABASE_LOGIN, value: azure }
- name: LAB_DATABASE_URL
  value: "postgresql+psycopg://{{ .Values.azure.labRole }}@{{ .Values.azure.databaseHost }}/aerotrace?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt"
- { name: LAB_SECRET_KEY_FILE, value: /vault/secret-key }
{{- else }}
- name: LAB_DATABASE_URL
  valueFrom: { secretKeyRef: { name: {{ .Values.secretName }}, key: database-url } }
- name: LAB_SECRET_KEY
  valueFrom: { secretKeyRef: { name: {{ .Values.secretName }}, key: secret-key } }
{{- end }}
{{- end }}
{{- define "vault" -}}
{ name: vault, csi: { driver: secrets-store.csi.k8s.io, readOnly: true, volumeAttributes: { secretProviderClass: {{ .Release.Name }}-{{ .class }} } } }
{{- end }}
{{- /* The model inside the cluster, by the address that Kubernetes gives, or the one of the values */ -}}
{{- define "llm.env" -}}
{{- if .root.Values.llm.enabled -}}
- { name: AEROTRACE_LLM_URL, value: "http://$({{ .root.Release.Name | upper | replace "-" "_" }}_LLM_SERVICE_HOST):8000/v1" }
- { name: AEROTRACE_LLM_MODEL, value: {{ .root.Values.llm.name | quote }} }
{{- else if .url -}}
- { name: AEROTRACE_LLM_URL, value: {{ .url | quote }} }
- { name: AEROTRACE_LLM_MODEL, value: {{ .model | quote }} }
{{- else -}}
- { name: AEROTRACE_LLM, value: "off" }
{{- end }}
{{- end }}
{{- /* Network rules apply a moment after a pod starts. This holds the program back until they do */ -}}
{{- define "closed" -}}
{{- if .Values.offline.enabled }}
initContainers:
  - name: wait-until-closed
    image: {{ .Values.lab.image }}
    imagePullPolicy: {{ .Values.imagePullPolicy }}
    command: [aerotrace-lab, check-offline, --wait]
    securityContext: {{- include "container" . | nindent 6 }}
{{- end }}
{{- end }}
