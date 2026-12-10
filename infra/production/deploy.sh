#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

sha=${1:-}
if [[ ! $sha =~ ^[a-f0-9]{40}$ ]]; then
    echo 'A full lowercase commit SHA is required.' >&2
    exit 2
fi
root=${WEBSEC_ROOT:-/opt/websec-inspector}
release="$root/releases/$sha"
[[ -d $release && -f $release/compose.yml && -f $release/Caddyfile && -f $root/.env ]] || {
    echo 'Release files or server configuration are missing.' >&2; exit 2;
}
exec 9>"$root/.deploy.lock"
flock -n 9 || { echo 'Another deployment is running.' >&2; exit 3; }

candidate=$(mktemp "$root/.candidate.XXXXXX")
previous=$(mktemp "$root/.previous.XXXXXX")
trap 'rm -f "$candidate" "$previous"' EXIT
printf 'IMAGE_TAG=sha-%s\nRELEASE_DIR=%s\n' "$sha" "$release" > "$candidate"
had_previous=false
if [[ -f $root/.release.env ]]; then
    if [[ -r $root/.release.env ]]; then
        cp "$root/.release.env" "$previous"
    else
        # Older/manual root deployments may leave this private metadata unreadable
        # to the dedicated deploy user. The atomically maintained current link
        # identifies the last successfully published release.
        current_release=$(realpath -e -- "$root/current" 2>/dev/null || true)
        current_sha=${current_release##*/}
        [[ $current_release == "$root/releases/$current_sha" &&
            $current_sha =~ ^[a-f0-9]{40}$ && -f $current_release/compose.yml ]] || {
            echo 'The previous release metadata is unreadable and current does not identify a valid release; repair ownership with sudo before deploying.' >&2
            exit 2
        }
        printf 'IMAGE_TAG=sha-%s\nRELEASE_DIR=%s\n' "$current_sha" "$current_release" > "$previous"
        echo 'Previous release metadata is unreadable; recovered it from current.' >&2
    fi
    had_previous=true
fi

compose() {
    local version_file=$1 config_dir=$2
    shift 2
    docker compose --project-name websec-production --env-file "$root/.env" \
        --env-file "$version_file" -f "$config_dir/compose.yml" "$@"
}

stop_running_apps() {
    local running service
    local services=()
    running=$(compose "$candidate" "$release" ps --services --status running)
    for service in backend worker zap; do
        if grep -Fxq "$service" <<<"$running"; then
            services+=("$service")
        fi
    done
    if ((${#services[@]})); then
        compose "$candidate" "$release" stop "${services[@]}"
    fi
}

compose "$candidate" "$release" config --quiet
compose "$candidate" "$release" pull postgres redis migrate backend frontend caddy
if $had_previous; then
    WEBSEC_ROOT="$root" WEBSEC_RELEASE_ENV="$previous" bash "$release/backup.sh"
fi
# Approval/history errors must fail while the old writers are still running.
# This command performs no migrations and does not create schema history.
if ! $had_previous; then
    compose "$candidate" "$release" up -d --wait --wait-timeout 120 postgres redis
fi
compose "$candidate" "$release" run --rm --no-deps migrate python schema_migrations.py --preflight

migration_may_have_committed=false
rollback() {
    local failure=$1
    trap - ERR
    if $migration_may_have_committed; then
        # Never start an older application against an upgraded schema.
        # Stop both services even when Docker does not report them as running:
        # a failed/partial `up` can leave containers that must stay down.
        compose "$candidate" "$release" stop backend worker zap || true
        echo 'Schema migration may have committed; automatic image rollback blocked. Keep maintenance and recover with a schema-compatible release or restore the verified backup.' >&2
        exit "$failure"
    fi
    if $had_previous; then
        cp "$previous" "$candidate"
        mv "$candidate" "$root/.release.env"
        local old_dir
        old_dir=$(sed -n 's/^RELEASE_DIR=//p' "$root/.release.env")
        if [[ -d $old_dir ]] && compose "$root/.release.env" "$old_dir" up -d --wait --wait-timeout 600 caddy; then
            echo 'Deployment failed; previous images and configuration restored.' >&2
        else
            echo 'Deployment and rollback failed; operator intervention required.' >&2
        fi
    else
        rm -f "$root/.release.env"
        echo 'First deployment failed; no previous release is available.' >&2
    fi
    exit "$failure"
}
trap 'rollback $?' ERR
stop_running_apps
compose "$candidate" "$release" up -d --wait --wait-timeout 120 postgres redis
migration_may_have_committed=true
compose "$candidate" "$release" run --rm --no-deps migrate
compose "$candidate" "$release" up -d --wait --wait-timeout 600 caddy
host=$(sed -n 's/^SITE_HOST=//p' "$root/.env" | head -n 1)
[[ $host =~ ^[a-zA-Z0-9.-]+$ ]] || { echo 'Invalid SITE_HOST.' >&2; false; }
curl --fail --silent --show-error --retry 10 --retry-all-errors --retry-delay 5 \
    --connect-timeout 10 --max-time 20 "https://$host/" >/dev/null
actual_sha=$(curl --fail --silent --show-error --connect-timeout 10 --max-time 20 "https://$host/version.txt")
[[ $actual_sha == "$sha" ]] || { echo 'Published version does not match deployment commit.' >&2; false; }
running=$(compose "$candidate" "$release" ps --services --status running)
if grep -Eq '^(worker|zap)$' <<<"$running"; then
    echo 'Unexpected scanner services are running.' >&2
    false
fi
# Probe paths without a controller action so a missing proxy rule creates no work.
for path in scans verification-challenges; do
    status=$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' \
        --connect-timeout 10 --max-time 20 --request POST "https://$host/api/$path/__deployment_probe__")
    [[ $status == 503 ]] || { echo 'Scan write routes are not blocked.' >&2; false; }
done
mv "$candidate" "$root/.release.env"
ln -sfn "$release" "$root/current"
echo "Deployment verified: $sha"
