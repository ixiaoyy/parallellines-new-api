#!/bin/sh
# Use the existing official Compose chain; append the private overlay only for an activated deployment.
set -eu

case "${1:-}" in
    ''|-*) echo 'compose-new-api: pass a Compose subcommand' >&2; exit 2 ;;
    release-image)
        shift
        recipes_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
        exec python3 -B "$recipes_dir/release-image.py" "$@"
        ;;
esac

marker=.deployment/workspace-ai-enabled
if [ ! -e "$marker" ] && [ ! -L "$marker" ]; then
    case ":${COMPOSE_FILE:-}:" in
        *:*/workspace-ai.overlay.yaml:*|*:workspace-ai.overlay.yaml:*)
            echo 'compose-new-api: remove the AI overlay from the baseline when the marker is off' >&2
            exit 1
            ;;
    esac
fi
if [ -e "$marker" ] || [ -L "$marker" ]; then
    if [ ! -f "$marker" ] || [ -L "$marker" ]; then
        echo 'compose-new-api: workspace-ai marker must be a regular file' >&2
        exit 1
    fi
    # 保留宿主已生效的官方文件链（包括统计覆盖），不要退回仓库示例 Compose。
    if [ -z "${COMPOSE_FILE:-}" ] || [ "${COMPOSE_PATH_SEPARATOR:-:}" != : ]; then
        echo 'compose-new-api: use the existing explicit official COMPOSE_FILE chain' >&2
        exit 1
    fi
    recipes_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
    overlay="$recipes_dir/workspace-ai.overlay.yaml"
    if [ ! -s "$overlay" ] || [ "$(timeout 10 docker network inspect --format '{{.Internal}}' parallellines-workspace-ai 2>/dev/null)" != true ]; then
        echo 'compose-new-api: workspace-ai overlay or internal network is unavailable' >&2
        exit 1
    fi
    case ":${COMPOSE_FILE}:" in
        *:"$overlay":*) ;;
        *) COMPOSE_FILE="$COMPOSE_FILE:$overlay" ;;
    esac
    export COMPOSE_FILE
    # Load the persisted profile along the official stack's existing default environment.
    profile=.deployment/workspace-ai-compose.env
    service_env=.deployment/workspace-ai-service.env
    if [ -L "$profile" ] || [ ! -f "$profile" ] || [ ! -s "$profile" ] ||
       [ -L "$service_env" ] || [ ! -f "$service_env" ] || [ ! -s "$service_env" ]; then
        echo 'compose-new-api: workspace-ai needs the persisted profile and private service env file' >&2
        exit 1
    fi
    if [ -n "${COMPOSE_ENV_FILES:-}" ]; then
        echo 'compose-new-api: verify the existing Compose env-file chain before attaching workspace-ai' >&2
        exit 1
    fi
    if [ -f .env ]; then
        set -- --env-file .env --env-file "$profile" "$@"
        timeout 25 docker compose --env-file .env --env-file "$profile" config --quiet || {
            echo 'compose-new-api: workspace-ai Compose preflight failed' >&2
            exit 1
        }
    else
        set -- --env-file "$profile" "$@"
        timeout 25 docker compose --env-file "$profile" config --quiet || {
            echo 'compose-new-api: workspace-ai Compose preflight failed' >&2
            exit 1
        }
    fi
fi

exec docker compose "$@"
