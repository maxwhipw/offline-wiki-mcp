#!/bin/sh
# Sets everything up: builds the image, downloads archives, starts the server. Safe to run again.
set -eu

usage() {
    cat <<'END'
Usage: ./setup.sh [options] [archive...]

With archive names, asks nothing. Without, shows a list and asks.

  --dir <path>   where to keep the archives (default: ./archives)
  --port <n>     the server's port on this computer (default: 8003)
  -h, --help     show this

The options are remembered in .env. Other settings: see .env.example.
END
}

say() { printf '%s\n' "$*"; }
fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

# A line of .env that sets $1, in any form Compose accepts.
line_of() { printf '^[[:space:]]*(export[[:space:]]+)?%s[[:space:]]*=' "$1"; }

# save NAME VALUE: sets one line of .env and leaves the others alone. Also sets it for this run,
# because Compose prefers a variable from the environment over .env.
save() {
    rm -f .env.new
    (
        umask 077
        grep -Ev "$(line_of "$1")" .env >.env.new || true
    )
    printf "%s='%s'\n" "$1" "$2" >>.env.new
    # Written back into the same file, which keeps its owner and permissions.
    cat .env.new >.env
    rm .env.new
    export "$1=$2"
}

# choose NAME VALUE: like save, for something given as an option.
choose() {
    eval "before=\${$1:-}"
    # shellcheck disable=SC2154
    if [ -n "$before" ] && [ "$before" != "$2" ]; then
        say "Note: $1 is also set in your environment, to '$before'. This run uses '$2'. Unset it, or other docker compose commands will use the old value."
    fi
    save "$1" "$2"
}

# Puts a path in single quotes, for a command that the user can copy.
quoted() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

# Gives a directory to the user the containers run as. Only root can, and only root needs to.
hand_over() { [ -z "$root" ] || chown -h "$container_user" "$1"; }

# Like mkdir -p, but hands over exactly the directories it creates.
make_directory() {
    [ ! -d "$1" ] || return 0
    make_directory "$(dirname "$1")"
    mkdir "$1"
    hand_over "$1"
}

here=$PWD
cd "$(dirname "$0")"

# Goes through the arguments once and puts the archive names back.
directory='' port='' left=$#
while [ "$left" -gt 0 ]; do
    argument=$1
    shift
    left=$((left - 1))
    case $argument in
    --dir | --port)
        [ "$left" -gt 0 ] && [ -n "$1" ] || fail "$argument needs a value."
        if [ "$argument" = --dir ]; then directory=$1; else port=$1; fi
        shift
        left=$((left - 1))
        ;;
    -h | --help) usage; exit 0 ;;
    -*) usage >&2; fail "Unknown option: $argument" ;;
    *) set -- "$@" "$argument" ;;
    esac
done
case $port in *[!0-9]*) fail "--port needs a number, not '$port'." ;; esac
case $directory in
*:* | *\'*) fail "The archive path can't contain a colon or a single quote: Docker or .env would misread it." ;;
'' | /*) ;;
*) directory=$here/$directory ;;
esac

command -v docker >/dev/null || fail "Docker isn't installed. Get it from https://docs.docker.com/get-docker/ and run this again."
docker compose version >/dev/null 2>&1 || fail "Docker Compose is missing. See https://docs.docker.com/compose/install/"
docker info >/dev/null 2>&1 || fail "Docker isn't running, or you aren't allowed to use it. Check with: docker info"

# The containers run as you, so the archives are yours. Never as root: without its privileges, root
# can't even write to your directories.
uid=$(id -u) gid=$(id -g) root='' behind_sudo=''
if [ "$uid" -eq 0 ]; then
    root=yes uid=1000 gid=1000
    if [ "${SUDO_UID:-0}" -ne 0 ]; then
        behind_sudo=yes uid=$SUDO_UID gid=${SUDO_GID:-$SUDO_UID}
    fi
fi

if [ ! -e .env ]; then
    (umask 077 && : >.env)
fi
# With sudo, .env stays editable without it. As plain root it stays root's, since it may hold a token.
[ -z "$behind_sudo" ] || chown -h "$uid:$gid" .env
[ -w .env ] || fail ".env belongs to another user. Take it over with: sudo chown $uid '$PWD/.env'"

[ -z "$directory" ] || choose OFFLINE_WIKI_DIR "$directory"
[ -z "$port" ] || choose OFFLINE_WIKI_PORT "$port"
if ! grep -Eq "$(line_of OFFLINE_WIKI_UID)" .env && [ -z "${OFFLINE_WIKI_UID:-}" ]; then
    save OFFLINE_WIKI_UID "$uid"
    save OFFLINE_WIKI_GID "$gid"
fi

say "Building the image. The first time takes a minute."
docker compose build --quiet server

# What Compose makes of .env, the environment and the defaults. Asked rather than worked out here, so
# that both always agree. Compose doubles every $ in its output.
settings=$(docker compose config --format json server | docker run --rm -i --network none "$(docker compose config --images server | head -n 1)" python -c '
import json, sys
server = json.load(sys.stdin)["services"]["server"]
print(next(v["source"] for v in server["volumes"] if v["target"] == "/archives").replace("$$", "$"))
print(server["user"])
print("token" if server["environment"]["OFFLINE_WIKI_TOKEN"].strip() else "open")
')
directory=$(printf '%s\n' "$settings" | sed -n 1p)
[ -n "$directory" ] || fail "Couldn't read the settings. Look at: docker compose config"
container_user=$(printf '%s\n' "$settings" | sed -n 2p)
case $container_user in
0:*)
    save OFFLINE_WIKI_UID "$uid"
    save OFFLINE_WIKI_GID "$gid"
    container_user=$uid:$gid
    ;;
esac
# Made here, because Docker would create a missing directory as root.
make_directory "$directory"
# The default directory comes with the checkout, so in root's checkout it is root's. Any other directory
# that already existed is not this script's to give away.
[ "$(cd "$directory" && pwd -P)" != "$(pwd -P)/archives" ] || hand_over "$directory"

# Progress is drawn for a person at a terminal. Docker refuses to do that without one.
if [ -t 0 ] && [ -t 1 ]; then terminal=''; else terminal=-T; fi
downloader() { docker compose run --rm $terminal download "$@"; }

# Tries it in the container, as the user that will do the downloading. That covers every cause.
check_writable() {
    if [ -n "$root" ] && [ -z "$behind_sudo" ]; then as_root=''; else as_root='sudo '; fi
    # shellcheck disable=SC2016
    answer=$(docker compose run --rm -T --entrypoint sh download -c \
        'file=$(mktemp /archives/.write-test.XXXXXX 2>/dev/null) && rm "$file" && echo yes || echo no')
    [ "$answer" = yes ] || fail "The containers run as user $container_user, which can't write to the archive directory. To allow it:

  ${as_root}chown $container_user $(quoted "$directory")

If that doesn't help, the disk may be mounted read-only. Nothing was downloaded."
}

if [ $# -eq 0 ]; then
    installed=$(find "$directory/" -maxdepth 1 -name '[!.]*.zim' | wc -l)
    [ -t 0 ] || [ "$installed" -gt 0 ] || fail "Nobody to ask. Name the archives, for example: ./setup.sh simple-wikipedia"
    if [ -t 0 ]; then
        downloader list
        say ""
        say "Which archives? Give one or more names with spaces between, for example: simple-wikipedia wikiquote"
        [ "$installed" -eq 0 ] || say "Or press Enter to keep what you have."
        printf '> '
        read -r answer
        # Split into words, without expanding * and the like.
        set -f
        # shellcheck disable=SC2086
        set -- $answer
        set +f
        [ $# -gt 0 ] || [ "$installed" -gt 0 ] || fail "Nothing chosen."
        if [ $# -gt 0 ]; then
            check_writable
            downloader get --dry-run "$@"
            printf 'Download now? [Y/n] '
            read -r answer
            case $answer in [Nn]*) fail "Stopped. Nothing was downloaded." ;; esac
        fi
    fi
fi
if [ $# -gt 0 ]; then
    check_writable
    downloader get "$@"
fi

say "Starting the server."
docker compose up -d --wait --wait-timeout 120 server ||
    fail "The server didn't start. If the port is taken, choose another: ./setup.sh --port 8010
Otherwise look at: docker compose logs server"

url=http://$(docker compose port server 8000)/mcp
command="claude mcp add --scope user --transport http offline-wiki $url"
if [ "$(printf '%s\n' "$settings" | sed -n 3p)" = token ]; then
    # Asks the server for its token when it is run, from any directory, rather than showing it here.
    # If that fails, nothing is added, instead of an empty token.
    ask="docker exec $(docker compose ps -q server | cut -c 1-12) printenv OFFLINE_WIKI_TOKEN"
    [ -z "$root" ] || [ -z "${SUDO_UID:-}" ] || ask="sudo $ask"
    command="token=\$($ask) && $command --header \"Authorization: Bearer \$token\""
fi
say ""
say "Ready: $url"
say "Add it to Claude Code with:"
say ""
say "  $command"
say ""
say "Other clients: see README.md."
