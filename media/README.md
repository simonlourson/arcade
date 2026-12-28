# Media server

Runs Jellyfin (streaming) and Transmission (downloads) in one Docker container,
so that neither is installed on Windows itself.

    Transmission -> C:\Media\downloads -> Jellyfin -> Fire Stick

Run all commands in PowerShell, from this folder.

## Install Docker

You need 64-bit Windows 10 22H2 or Windows 11 23H2 or newer, 8 GB of RAM, and
virtualization enabled in the BIOS.

In PowerShell **as administrator**, install WSL, then restart the PC:

    wsl --install --no-distribution

After the restart, install Docker Desktop:

    wsl --update
    winget install --exact --id Docker.DockerDesktop

Start Docker Desktop from the Start menu, accept the terms and wait until it says
the engine is running. In Settings > General, turn on "Start Docker Desktop when
you sign in". Open a new PowerShell window and check that it works:

    docker run --rm hello-world

## Set up

Create the shared folder, and the file holding the Transmission password:

    New-Item -ItemType Directory -Force C:\Media
    Copy-Item media.env.example media.env
    notepad media.env

Git ignores `media.env`.

## Build

    docker build -t arcade-media .

## Run

    docker run -d --name media `
      --restart unless-stopped --stop-timeout 30 `
      --env-file media.env `
      -p 8096:8096 -p 9091:9091 -p 51413:51413/tcp -p 51413:51413/udp `
      -v C:\Media:/media `
      -v media-config:/config `
      -v media-cache:/cache `
      arcade-media

You only need this once: afterwards the container starts with Docker Desktop.

| What         | Address on this PC      | Sign in with              |
|--------------|-------------------------|---------------------------|
| Jellyfin     | <http://localhost:8096> | the account you create    |
| Transmission | <http://localhost:9091> | the values in `media.env` |

## Files

| Windows                     | In the container    | Content                  |
|-----------------------------|---------------------|--------------------------|
| `C:\Media\downloads`        | `/media/downloads`  | Finished downloads       |
| `C:\Media\incomplete`       | `/media/incomplete` | Downloads in progress    |
| `media-config` (Docker)     | `/config`           | Settings of both programs |
| `media-cache` (Docker)      | `/cache`            | Jellyfin's cache         |

Open `C:\Media` in Explorer to see, add or delete files. Settings stay in Docker
volumes because Jellyfin's database is not reliable in a Windows folder.

To use another folder, change `C:\Media` in the `docker run` command.

## Set up Jellyfin

Open <http://localhost:8096> and create your account. Add a library with the
content type **Home Videos and Photos** and the folder `/media/downloads`. This
type shows files as they are, with no naming rules.

If a new file does not appear, use Dashboard > Libraries > Scan All Libraries.

## Watch on the Fire Stick

Find this PC's IPv4 address:

    ipconfig

In the Jellyfin app, enter `http://<address>:8096` by hand: automatic discovery
does not work through Docker. Reserve the address in your router so that it does
not change.

If it does not connect, make sure the network is set to Private in Windows, then
allow the two web pages through the firewall, **as administrator**:

    New-NetFirewallRule -DisplayName "Arcade media" -Direction Inbound -Protocol TCP -LocalPort 8096,9091 -Profile Private -Action Allow

Streaming stops when the PC sleeps. To turn sleep off while plugged in:

    powercfg /change standby-timeout-ac 0

Do not forward ports 8096 or 9091 in your router.

## Everyday commands

    docker ps                  # is it running?
    docker logs -f media       # show the logs, Ctrl+C to leave
    docker stop media          # stop, for example before playing
    docker start media         # start again
    docker stats media         # CPU and memory use

After `docker stop`, the container stays stopped until you start it again.
Quit Docker Desktop as well to free its memory.

## Update

Change the version in the first `FROM` line of the `Dockerfile`, then:

    docker build --pull --no-cache -t arcade-media .
    docker stop media
    docker rm media

Then use the `docker run` command above. Your files and settings are kept. Do the
same, without the build, after changing `media.env`.

## Uninstall

    docker stop media
    docker rm media
    docker rmi arcade-media

This deletes the settings of both programs, but not `C:\Media`:

    docker volume rm media-config media-cache

To remove Docker itself:

    winget uninstall --exact --id Docker.DockerDesktop

## Limits

Video conversion uses the processor, not the graphics chip, so it can slow down
games. Files that the Fire Stick plays directly, such as H.264, avoid it.
