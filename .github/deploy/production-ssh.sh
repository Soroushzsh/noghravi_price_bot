#!/bin/sh
set -eu

project_dir="$HOME/noghravi_price_bot"

case "${SSH_ORIGINAL_COMMAND:-}" in
  'rsync --server '*)
    exec /usr/bin/rrsync -wo "$project_dir"
    ;;
  deploy-noghre-time)
    cd "$project_dir"
    docker compose build
    docker compose up -d --remove-orphans --wait --wait-timeout 240
    docker compose ps
    ;;
  *)
    printf '%s\n' 'Unsupported production deployment command.' >&2
    exit 1
    ;;
esac
