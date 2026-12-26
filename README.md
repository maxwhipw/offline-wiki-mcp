# offline-wiki-mcp

Gives AI agents an offline Wikipedia, and more: Wiktionary, Wikiquote, Wikisource, iFixit, Stack Exchange and anything
else in the [Kiwix catalogue](https://library.kiwix.org). Everything runs in one small Docker container on your
computer. No accounts, no rate limits, and no lookups leave your machine.

It is an [MCP](https://modelcontextprotocol.io) server with four tools:

| Tool | What it does |
|---|---|
| `wiki_find` | Finds articles by title |
| `wiki_search` | Searches the full text of one archive, or of all of them |
| `wiki_read` | Returns an article as clean text, without citations and link markup |
| `wiki_archives` | Lists what is installed, and how old it is |

## Set up

You need [Docker](https://docs.docker.com/get-docker/) Engine 25 or newer with Compose 2.20 or newer, on Linux. macOS
should work too, but nobody has tested it.

```sh
git clone https://github.com/maxwhipw/offline-wiki-mcp.git
cd offline-wiki-mcp
./setup.sh
```

The script shows a list of archives with their sizes, asks which you want, downloads them, starts the server, and
prints the command that adds it to Claude Code. It is safe to run again.

To skip the questions, name the archives:

```sh
./setup.sh simple-wikipedia wikiquote
```

`--dir <path>` keeps the archives somewhere else, `--port <n>` changes the port from 8003. Both are remembered in
`.env`. All settings are explained in `.env.example`. After editing `.env`, run `./setup.sh` again.

## Connect your agent

**Claude Code**

```sh
claude mcp add --scope user --transport http offline-wiki http://127.0.0.1:8003/mcp
```

Start a new session and ask something, for example: "Use offline-wiki to look up how penguins stay warm."

`skills/offline-wiki` teaches an agent when and how to use the tools. To install it, copy that directory into
`~/.claude/skills/`.

**Any other client** that supports MCP over streamable HTTP: use the URL `http://127.0.0.1:8003/mcp`. Many clients take
a configuration like this:

```json
{
  "mcpServers": {
    "offline-wiki": { "type": "http", "url": "http://127.0.0.1:8003/mcp" }
  }
}
```

**Does it help local models?** We asked them about 11 obscure facts that are in the archives, three times each. Two 30B
models got 65 of 66 answers right with this server and 3 of 66 without it. A 4B model went from 2 to 23 of 33, so it still
makes mistakes. General knowledge questions were right either way. The model must be able to call tools. See
[the details](docs/local-models.md).

**Local models:** a long article can be bigger than a small model's whole context. Set a limit in `.env` and run
`./setup.sh`. With a context of 32,000 tokens, this leaves room for several articles:

```sh
OFFLINE_WIKI_MAX_CHARS=30000
```

Longer articles are then cut, with a note that tells the model how to read on or pick a section.

## Choose archives

```sh
docker compose run --rm download list                                  # the short list, with current sizes
docker compose run --rm download list --search "chemistry" --lang eng  # everything in the Kiwix catalogue
docker compose run --rm download get --dry-run wikipedia               # size and free disk space
```

Then run `./setup.sh <name...>`. The running server picks up new archives by itself.

Many archives come in several versions. Pick one by adding it to the name, for example `wikipedia:maxi`:

| Version | Contents |
|---|---|
| `mini` | Introductions only |
| `nopic` | Full text without pictures. The default, because agents only read the text |
| `maxi` | Full text and pictures |

Not sure? `simple-wikipedia` is a good start at about 1 GB. The full `wikipedia` is about 50 GB.

An interrupted download resumes when you run the same command again. Each archive is checked against the checksum Kiwix
publishes before it is used. To check them again later:

```sh
docker compose run --rm download verify
```

## Update

Archives are snapshots, and Kiwix publishes new ones every few months. Run `./setup.sh <name>` again to get the newest
release. The server switches to it once it is complete. The old file stays until you delete it.
If the disk space doesn't come back after deleting an archive, run `docker compose restart server`: the server may
still have the file open.

To update the server itself:

```sh
git pull
./setup.sh
```

## Share it with other computers

By default, only programs on your own computer can reach the server. To open it up:

1. Set a token in `.env`: `OFFLINE_WIKI_TOKEN=` followed by the output of `openssl rand -hex 32`.
2. Add the name others will use, for example `OFFLINE_WIKI_ALLOWED_HOSTS=wiki.example.org`. The server refuses requests
   for names it doesn't know, which stops websites from reaching it through your browser.
3. Run `./setup.sh` to apply both, and check that the token is asked for. This must print `401`:
   `curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8003/mcp`
4. Only then put a proxy that handles HTTPS in front of `http://127.0.0.1:8003`, such as Caddy, nginx or your VPN's own.
   Without HTTPS, anyone on the way can read the token.

Keep to that order. The token is the only thing that protects a shared server. The check on names doesn't: a proxy may
replace the name with `127.0.0.1`, as nginx does unless you add `proxy_set_header Host $host;`.

Clients then send the token:

```sh
claude mcp add --scope user --transport http offline-wiki https://wiki.example.org/mcp --header "Authorization: Bearer <token>"
```

Don't change the `127.0.0.1` in `compose.yaml` to a VPN address. If Docker starts before that address exists, the
container comes up without a network.

## Optional extras

Two other projects can serve the same archives. Both are off by default.

```sh
docker compose --profile web up -d     # kiwix-serve: browse the archives at http://127.0.0.1:8484
docker compose --profile full up -d    # openzim-mcp: more tools, longer answers, at http://127.0.0.1:8002/mcp
```

`full` needs `OFFLINE_WIKI_TOKEN`. Without it, Docker reports that `full-needs-a-token` failed and doesn't start it.
`web` needs a restart to show new archives: `docker compose restart web`.

## Troubleshooting

| Problem | What to do |
|---|---|
| Something is wrong and you don't know what | `docker compose ps`, then `docker compose logs server` |
| The port is already in use | `./setup.sh --port 8010`, and use that port in your client |
| `421 Invalid Host header` | Add the name you connect with to `OFFLINE_WIKI_ALLOWED_HOSTS` |
| `401 unauthorized` | The client isn't sending the token from `.env` |
| The containers "can't write to the archive directory" | It belongs to another user. `./setup.sh <name>` prints the command that fixes it |
| `the server is busy` | More than four calls at once, and some took long. Try again |
| "can't open ..., maybe incomplete or damaged" | Until you fix it, the server uses an older release if you still have one. Run `verify`. If the file is damaged, delete it and download it again |
| "... is damaged (...). Check it with `verify`" | The archive opens, but a part of it is broken. Run `verify`, delete the damaged file and download it again |
| A `docker exec` job stops after 10 minutes | On purpose: a forgotten job could otherwise use a CPU core for days. Raise `OFFLINE_WIKI_EXEC_LIMIT` if you need longer. Jobs run as root (`-u 0`) are only logged, because the server isn't allowed to stop them |

To check the server without an agent:

```sh
curl -s http://127.0.0.1:8003/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"wiki_archives","arguments":{}}}'
```

To remove everything: `docker compose --profile "*" down --rmi all`, then delete this directory, and the archive
directory if you chose another one.

## Safety

- The container runs without root, without extra privileges, with a read-only file system and read-only archives, and
  with limits on CPU, memory and processes.
- Articles can contain anything, including text that looks like instructions. The tools tell the agent to treat it as
  reference material only. That helps, but it's no guarantee.

## Licence

Copyright (C) 2026 offline-wiki-mcp contributors.

This is free software under the GNU General Public License, version 3 or (at your option) any later version. It comes
without any warranty. See [LICENSE](LICENSE). The software it builds on is listed in [NOTICE.md](NOTICE.md).

The archives are not part of this project and have their own licences. Wikipedia's text, for example, is under
CC BY-SA. Check an archive's licence before you republish anything from it.

Working on the code: [docs/development.md](docs/development.md).
