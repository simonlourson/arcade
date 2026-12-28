# Media server

Runs Jellyfin (streaming) and Transmission (downloads) in one Docker container,
so that neither is installed on Windows itself.

    Transmission -> C:\Media\downloads -> shows, movies -> Jellyfin -> Fire Stick

Docker Engine runs inside Ubuntu, in WSL2. Docker Desktop is not needed.

Run `docker` commands in the Ubuntu terminal, in this folder:

    cd /mnt/c/Users/<you>/dev/arcade/media

Run the other commands in PowerShell.

## Install Docker

You need 64-bit Windows 11 22H2 or newer, 8 GB of RAM, and virtualization
enabled in the BIOS.

In PowerShell **as administrator**, install WSL, then restart the PC:

    wsl --install --no-distribution

After the restart, install Ubuntu, and choose a user name and password when it
asks:

    wsl --update
    wsl --install -d Ubuntu

In the Ubuntu terminal, install Docker and let your user run it:

    sudo apt update
    sudo apt install -y docker.io docker-buildx
    sudo usermod -aG docker $USER

Close the Ubuntu terminal, open it again and check that it works:

    docker run --rm hello-world

## Set up the network

So that other devices can reach the container, open the WSL settings.
The file does not exist at first: answer Yes when Notepad offers to create it.

    notepad $env:USERPROFILE\.wslconfig

Add these lines and save:

    [wsl2]
    networkingMode=mirrored

Then restart WSL:

    wsl --shutdown

## Set up

Create the shared folder, and the file holding the Transmission password:

    New-Item -ItemType Directory -Force C:\Media
    Copy-Item media.env.example media.env
    notepad media.env

Git ignores `media.env`.

## Build

    docker build -t arcade-media .

## Run

    docker run -d --name media \
      --restart unless-stopped --stop-timeout 30 \
      --env-file media.env \
      -p 8096:8096 -p 9091:9091 -p 51413:51413/tcp -p 51413:51413/udp \
      -v /mnt/c/Media:/media \
      -v media-config:/config \
      -v media-cache:/cache \
      arcade-media

This also starts the server. You only need this once: afterwards, see "Start and
stop".

| What         | Address on this PC      | Sign in with              |
|--------------|-------------------------|---------------------------|
| Jellyfin     | <http://127.0.0.1:8096> | the account you create    |
| Transmission | <http://127.0.0.1:9091> | the values in `media.env` |

Use `127.0.0.1`, not `localhost`: with mirrored networking, `localhost` can hang.

## Files

| Windows                     | In the container    | Content                  |
|-----------------------------|---------------------|--------------------------|
| `C:\Media\downloads`        | `/media/downloads`  | Finished downloads       |
| `C:\Media\incomplete`       | `/media/incomplete` | Downloads in progress    |
| `C:\Media\shows`            | `/media/shows`      | Episodes, sorted         |
| `C:\Media\movies`           | `/media/movies`     | Movies, sorted           |
| `media-config` (Docker)     | `/config`           | Settings of both programs |
| `media-cache` (Docker)      | `/cache`            | Jellyfin's cache         |

Open `C:\Media` in Explorer to see, add or delete files. Settings stay in Docker
volumes because Jellyfin's database is not reliable in a Windows folder.

To use another folder, change `/mnt/c/Media` in the `docker run` command. In
Ubuntu, `C:\` is `/mnt/c/`.

## Set up Jellyfin

Open <http://127.0.0.1:8096> and create your account. Add two libraries:

| Content type | Folder          |
|--------------|-----------------|
| Shows        | `/media/shows`  |
| Movies       | `/media/movies` |

The server creates both folders when it starts.

If a new file does not appear, use Dashboard > Libraries > Scan All Libraries.

## How downloads are sorted

When a download finishes, `organize.py` files it by its name:

    the.show.s01e02.1080p.mkv -> shows/The Show/Season 01/The Show S01E02.mkv
    the.movie.2024.1080p.mkv  -> movies/The Movie (2024)/The Movie (2024).mkv

The sorted file is a hard link to the download: it takes no extra space and
Transmission can keep seeding. If the folder does not allow links, it is a copy.
To free the space, delete both.

A name without an episode number or a year stays in `downloads` only. Rename the
file there, then sort all the downloads again:

    docker exec media /organize.py

This also brings back sorted files that you deleted but whose download you kept.
To see what was sorted:

    docker exec media cat /config/organize.log

## Watch on the Fire Stick

Find this PC's IPv4 address:

    ipconfig

In the Jellyfin app, enter `http://<address>:8096` by hand: automatic discovery
does not work through Docker. Reserve the address in your router so that it does
not change.

If it does not connect, check that Windows treats your home network as Private,
not Public:

    Get-NetConnectionProfile

If `NetworkCategory` says Public, change it, **as administrator**, using the name
shown in `InterfaceAlias`:

    Set-NetConnectionProfile -InterfaceAlias "Wi-Fi" -NetworkCategory Private

Then allow the two web pages through both firewalls, Windows and WSL, **as
administrator**:

    New-NetFirewallRule -DisplayName "Arcade media" -Direction Inbound -Protocol TCP -LocalPort 8096,9091 -Profile Private -Action Allow
    New-NetFirewallHyperVRule -Name ArcadeMedia -DisplayName "Arcade media" -Direction Inbound -VMCreatorId "{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}" -Protocol TCP -LocalPorts 8096,9091

Streaming stops when the PC sleeps. To turn sleep off while plugged in:

    powercfg /change standby-timeout-ac 0

Do not forward ports 8096 or 9091 in your router.

## Start and stop

The server does not start with Windows. To start it, open Ubuntu from the Start
menu and run:

    docker start media

Leave the window open while you use the server: WSL stops when nothing uses it,
and the server stops with it.

To stop it, for example before playing:

    docker stop media

Then, to free the memory WSL uses, run this in PowerShell. It stops everything in
WSL:

    wsl --shutdown

## Everyday commands

    docker ps                  # is it running?
    docker logs -f media       # show the logs, Ctrl+C to leave
    docker stats media         # CPU and memory use

## Update

After a change to the files in this folder, or to the version in the first `FROM`
line of the `Dockerfile`:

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

To remove the firewall rules, **as administrator**:

    Remove-NetFirewallRule -DisplayName "Arcade media"
    Remove-NetFirewallHyperVRule -Name ArcadeMedia

To remove Ubuntu and Docker, **with everything stored in Ubuntu**:

    wsl --unregister Ubuntu

Also remove the `networkingMode` line from `.wslconfig`.

## Limits

Video conversion uses the processor, not the graphics chip, so it can slow down
games. Files that the Fire Stick plays directly, such as H.264, avoid it.
