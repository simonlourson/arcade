#!/bin/bash
# Runs Jellyfin and Transmission. If either one exits, stops the other and exits
# too, so that Docker's restart policy restarts both.
set -u

if [ -z "${TRANSMISSION_USER:-}" ] || [ -z "${TRANSMISSION_PASS:-}" ]; then
    echo "Set TRANSMISSION_USER and TRANSMISSION_PASS in media.env" >&2
    exit 1
fi

if ! mkdir -p /config/transmission /media/downloads /media/incomplete; then
    echo "Cannot write to /config or /media: check the -v options" >&2
    exit 1
fi

stopping=0
trap 'stopping=1' TERM INT

# LD_PRELOAD is set by the base image, for Jellyfin only.
env -u LD_PRELOAD transmission-daemon --foreground \
    --config-dir /config/transmission \
    --download-dir /media/downloads \
    --incomplete-dir /media/incomplete \
    --auth --username "$TRANSMISSION_USER" --password "$TRANSMISSION_PASS" \
    --allowed "*.*.*.*" \
    --port 9091 --peerport 51413 --no-portmap &
transmission=$!

/jellyfin/jellyfin &
jellyfin=$!

# Returns when a program exits or when "docker stop" sends TERM.
wait -n
[ "$stopping" = 1 ] || echo "Jellyfin or Transmission exited, stopping the container" >&2

kill -TERM "$transmission" "$jellyfin" 2>/dev/null
wait "$transmission"
wait "$jellyfin"

[ "$stopping" = 1 ]
