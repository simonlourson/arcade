# Jellyfin and Transmission in one image. See README.md.
FROM jellyfin/jellyfin:12.4

RUN apt-get update \
 && apt-get install --no-install-recommends --yes ca-certificates python3 transmission-daemon \
 && rm -rf /var/lib/apt/lists/*

COPY --chmod=755 entrypoint.sh organize.py /

# Neither program needs root. The base image makes /config and /cache writable.
ENV HOME=/config
USER 1000:1000

# Jellyfin, Transmission web page, Transmission peers
EXPOSE 8096 9091 51413/tcp 51413/udp

ENTRYPOINT ["/entrypoint.sh"]
