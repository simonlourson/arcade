#!/bin/bash
# Runs Jellyfin and Transmission. If either one exits, stops the other and exits
# too, so that Docker's restart policy restarts both.
set -u

if [ -z "${TRANSMISSION_USER:-}" ] || [ -z "${TRANSMISSION_PASS:-}" ]; then
    echo "Set TRANSMISSION_USER and TRANSMISSION_PASS in media.env" >&2
    exit 1
fi

if ! mkdir -p /config/transmission /media/downloads /media/incomplete \
        /media/shows /media/movies; then
    echo "Cannot write to /config or /media: check the -v options" >&2
    exit 1
fi

# Have Transmission run organize.py when a torrent finishes. It has no command
# line option for this, so it goes in its settings.
python3 - /config/transmission/settings.json <<'EOF' || exit 1
import json, pathlib, sys

path = pathlib.Path(sys.argv[1])
settings = json.loads(path.read_text()) if path.exists() else {}
settings["script-torrent-done-enabled"] = True
settings["script-torrent-done-filename"] = "/organize.py"
path.write_text(json.dumps(settings, indent=4))
EOF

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
