# feedmylibrary

Telegram bot that takes links from any site yt-dlp supports (YouTube, SoundCloud, Vimeo, X, TikTok, Bandcamp and 1000+ more), tags them via iTunes, Deezer and MusicBrainz, and files them into per-user music libraries for Navidrome or Jellyfin.

## Roles

| Role | Can do |
|---|---|
| admin | Everything, plus user management, invites, max size review and broadcasts |
| privileged | Creates libraries and requests push access to other public libraries |
| basic | Saves to their default library and subscribes to public libraries |

The admin is set by `ADMIN_TELEGRAM_ID` and registered on first message. The admin follows the same rules as everyone: quota, download limit, max size review, video limit and video lease all apply, and can be set with `/u <admin id> ...`. Only halt, purge and role changes cannot target the admin. Everyone else joins by tapping an invite link.

## Libraries

Every user has a private default library named after them. It can be emptied but never deleted.

- A **public** library is listed for everyone. Anyone can subscribe to it, no approval needed.
- A **private** library is invisible to everyone but its members.
- Pushing to someone else's public library (`lib=<name>` on a card) sends the owner an Allow/Deny prompt. Once allowed, that user can keep pushing until the owner kicks them.
- You can delete songs you added. A library's owner can delete any song in it.

## Videos

Users with video access get a choice of audio or video when they send a link. Videos are private to the user, stored under `MEDIA_DIR/videos/<user>/`, and leased: when the lease runs out the file is deleted. The user's storage quota covers videos too.

- `/v` lists your videos as buttons. Each one can be sent to the chat or deleted.
- The default lease is 4h until changed with `/lease`.
- With no lease, the video is sent to the chat and not kept.
- Videos prefer H.264 + AAC at up to 1080p so they play everywhere. Telegram bots can only upload 50M; larger videos stay on the server.

## Jellyfin

The bot automatically keeps a Jellyfin server in sync with its users, libraries, access policies, and newly saved or deleted media. Setup and details: [docs/jellyfin.md](docs/jellyfin.md).

## Commands

Commands read like a shell: `<command> <target> <verb> [value]`, and `no <verb>` undoes. Users are always referenced by ID.

| Command | Result |
|---|---|
| `<link>` | Card with detected fields, cover and quick edit buttons (Artist, Title, Album, Genre, Library) |
| `<link> a=Ola Runt l=IDCILY lib=mix` | Card with those fields pre-filled |
| tap a card button, or reply `g=Hip-Hop t=-` | Edit any field (`-` clears a field) |
| `/s` | Save the card |
| `/s <link>` | Probe and save in one step |
| `/l` | Retry the metadata lookup |
| `/c` | Cancel the card |
| `/d <id>` or reply `/d` | Delete a song |
| `/ls` | Recent songs |
| `/ls <library>` | Songs in a library you can see |
| `/v` | Your videos |
| `/u` | Your account, usage and Jellyfin login |
| `/u pass <new>` | Change your Jellyfin password |
| `/u reset` | Generate a new random Jellyfin password |
| `/ss` | Server stats: users, libraries, songs, downloads, storage, last download, admin, max size, limited users |
| `/lib` | Libraries |
| `/lib <name>` | Members |
| `/lib <name> new` / `new public` | Create a library |
| `/lib <name> public` / `private` | Change visibility |
| `/lib <name> sub` / `no sub` | Subscribe or unsubscribe |
| `/lib <name> kick <id>` | Stop them pushing; they keep listening |
| `/lib <name> remove <id>` | Remove them from the library entirely |
| `/lib <name> delete` | Delete; a default library is only emptied |

Keys: `a` artist, `t` title, `l` album, `g` genre, `lib` library.

### Admin

| Command | Result |
|---|---|
| `/i` / `/i priv` | Invite link for a basic or privileged user. Optional days: `/i priv 30` |
| `/u` | All users (`/u me` for your own details) |
| `/u sync` | Sync and scan Jellyfin now |
| `/u <id>` | One user (including Jellyfin status) |
| `/u <id> halt` / `no halt` | Halt indefinitely or resume; files are kept |
| `/u <id> halt 15d` | Halt once for 15 days, then access returns on its own |
| `/u <id> quota 500M` / `no quota` | Total storage quota (audio + video) |
| `/u <id> limit 15 1d` / `no limit` | At most 15 downloads (audio + video) in any rolling window (`m h d w`, e.g. `30m`, `1d12h`) |
| `/u <id> a 50M` / `a no limit` | Max file size per audio download (`a` or `audio`) |
| `/u <id> a quota 500M` / `a no quota` | Audio-only storage quota |
| `/u <id> v` / `no v` | Allow or remove video (`v` or `video`) |
| `/u <id> v 50M` / `v no limit` | Max file size per video download |
| `/u <id> v quota 500M` / `v no quota` | Video-only storage quota |
| `/u <id> v lease 15d` / `inf` / `default` / `no lease` | Retention lease for that user's videos (`no lease` = send only) |
| `/u <id> basic` / `priv` | Change role |
| `/u <id> reset` | Reset a user's Jellyfin password |
| `/u <id> purge` | Delete the user, their libraries and every song they added |
| `/max 250M` / `/max no` | Downloads larger than this wait for admin approval |
| `/pm <text>` | Message every user. Send a photo with `/pm <text>` as caption to include it |
| `/lease 4h` / `/lease inf` / `/lease no` | Default lease; `no` means send only |
| `/cookies` | List loaded cookie files; attach a Netscape `.txt` with caption `/cookies x` (or `youtube`, `ig`) to add/update; `/cookies no [site]` removes |
| `/paths` | Where everything is stored, and whether it is writable |
| `/log [id]` | Audit log |

Errors are one line, e.g. `❌ insufficient permissions`. Full tracebacks go to the log.

## Storage

Point the bot at one folder with `MEDIA_DIR` and everything goes inside it:

```
MEDIA_DIR/music/<library>/<Artist>/<Album>/<Song>.<native ext>
MEDIA_DIR/videos/<user>/<Video> [<id>].mp4
```

On startup the bot checks every folder is writable, exits with a clear message if not, creates any missing library and video folders, and logs where everything is. `/paths` shows the same as admin. Downloads are staged in `.incoming` inside `music/` and `videos/` and moved atomically when complete. New database columns are added automatically.

## Configuration

Copy `.env.example` to `.env`. It only holds what the bot cannot know on its own; everything else (leases, limits, quotas, max size) is set by the admin in Telegram.

| Variable | Description |
|---|---|
| `TELEGRAM_TOKEN` | Bot token from @BotFather |
| `ADMIN_TELEGRAM_ID` | Your Telegram ID. Send `/help` to the bot to see it. |
| `MEDIA_DIR` | The one folder holding `music/` and `videos/`. In Docker it is mounted at `/media` in both the bot and Jellyfin |
| `DB_PATH` | SQLite database |
| `USER_AGENT` | MusicBrainz requires a contact URL or email |
| `COOKIES_FILE` | Optional Netscape-format `cookies.txt` for yt-dlp (defaults to `cookies.txt` and `cookies/*.txt` next to the database; can also be uploaded in Telegram via `/cookies`) |
| `YTDLP_PROXY` | Optional HTTP/SOCKS proxy URL for yt-dlp only |
| `JELLYFIN_URL` | How the bot reaches Jellyfin. Leave empty to disable the integration |
| `JELLYFIN_PUBLIC_URL` | Address users open; sent with their login |
| `JELLYFIN_API_KEY` | API key from the Jellyfin dashboard |
| `JELLYFIN_MEDIA_PATH` | Where Jellyfin sees `MEDIA_DIR`. Defaults to the same path, which is right when both containers mount it at `/media` |
| `PUID` / `PGID` | User and group the containers run as |

## Run locally

Requires Python 3.10+, ffmpeg and deno.

```sh
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python main.py
```

## Tests

```sh
pytest
```

## Deploy

```sh
docker compose up -d --build
```

YouTube breaks yt-dlp regularly. To update it, rebuild the image:

```sh
docker compose build --pull --no-cache && docker compose up -d
```
