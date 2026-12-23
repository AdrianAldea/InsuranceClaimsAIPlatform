{{/*
Pieces that several files use. A file that starts with "_" makes nothing in the cluster.
*/}}

{{/* Labels on every object: kubectl get all -n claims -l app.kubernetes.io/name=api */}}
{{- define "claims.labels" -}}
{{ include "claims.selector" . }}
app.kubernetes.io/part-of: claims
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
helm.sh/chart: {{ .root.Chart.Name }}-{{ .root.Chart.Version }}
{{- end }}

{{/* The labels that connect a Service to its containers. They may never change. */}}
{{- define "claims.selector" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
{{- end }}

{{/*
The same rules for every pod: a normal user, never root, and no key to the cluster itself
(Kubernetes would otherwise mount one that none of these programs needs).
*/}}
{{- define "claims.podSecurity" -}}
automountServiceAccountToken: false
enableServiceLinks: false
securityContext:
  runAsNonRoot: true
  runAsUser: {{ .uid }}
  runAsGroup: {{ .gid | default .uid }}
  fsGroup: {{ .gid | default .uid }}
  seccompProfile: { type: RuntimeDefault }
{{- end }}

{{- define "claims.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  capabilities: { drop: [ALL] }
{{- end }}

{{/* One value from the secret, as an environment variable. */}}
{{- define "claims.secretEnv" -}}
- name: {{ .name }}
  valueFrom: { secretKeyRef: { name: claims-secrets, key: {{ .key }} } }
{{- end }}

{{/*
Waits until the migrations of this release are done. Like "depends_on: migrate" in
compose.yaml. It asks the database instead of the job, so it needs no access to the cluster.
*/}}
{{- define "claims.waitForMigrations" -}}
- name: wait-for-migrations
  image: {{ .Values.images.api }}
  command:
    - sh
    - -c
    - |
      until alembic -c services/api/alembic.ini current --check-heads >/dev/null 2>&1; do
        echo "waiting for the migrations"; sleep 2
      done
  env:
    {{- include "claims.secretEnv" (dict "name" "DB_PASSWORD" "key" "db-password") | nindent 4 }}
    - name: DATABASE_URL
      value: postgresql+psycopg://claims:$(DB_PASSWORD)@db:5432/claims
    # While the database starts, a connection can hang for minutes instead of failing.
    - { name: PGCONNECT_TIMEOUT, value: "3" }
  {{- include "claims.containerSecurity" . | nindent 2 }}
{{- end }}
