# Jellyfin integration

The bot keeps a Jellyfin server in step with its own users, libraries, and saved media automatically. Every bot user gets a Jellyfin account, and each account can see exactly the libraries that user can see in the bot.

## What gets synced

| Bot | Jellyfin |
|---|---|
| Library `mix` | Music library `mix` at `/media/music/mix` |
| User with video access | Home videos library `<user> videos` at `/media/videos/<user>` |
| Song or video saved/deleted/expired | Triggers an immediate Jellyfin scan on that library |
| New user (`/start <invite>`) | Account with the same name and a random password, sent to the user once in Telegram |
| Owner, pusher or subscriber of a library | That library is enabled in the account's access list |
| `/lib <name> kick <id>` | Nothing; kick only stops pushing, the user still listens |
| Unsubscribed, `/lib <name> remove <id>`, library deleted | Access removed, library removed |
| `/u <id> halt` | Account disabled |
| `/u <id> no halt` | Account enabled |
| `/u <id> purge` | Account deleted |

Sync runs at startup, immediately after membership/user/library changes, and every 5 minutes. Saving or deleting a song/video immediately triggers a Jellyfin library scan (`POST /Items/{id}/Refresh`) so new files show up right away even on network or Docker mounts where real-time monitoring does not fire. If Jellyfin is down, the bot keeps working and catches up on the next sync.

## Automatic adoption and safety

- **Bot-path libraries are adopted automatically:** if a Jellyfin library already points to the bot's folder (e.g. `/media/music/mix`), its Jellyfin id is recorded automatically so users immediately keep access.
- **Unrelated libraries are never touched:** libraries you created yourself pointing elsewhere (e.g. `/media/movies` or `/media/music/handmade`) are never modified or removed.
- **Non-admin same-name accounts are adopted automatically:** if a non-admin Jellyfin account already matches a bot user's name, its id is recorded and its folder access is kept in sync.
- **Jellyfin administrators are never touched:** accounts with `IsAdministrator` are always left alone. The bot admin uses their own Jellyfin admin account.
- **New accounts are locked down before login is sent:** `EnableAllFolders` and `EnableContentDeletion` are turned off immediately; if lockdown fails, the account is deleted and retried on the next sync.

## Setup with Docker

Jellyfin only supports Docker on Linux hosts.

### 1. Paths

Everything lives in one host folder:

```
/mnt/cloudstack/media/music/<library>/<Artist>/<Album>/<Song>
/mnt/cloudstack/media/videos/<user>/<Video>
```

In `.env`:

```
MEDIA_DIR=/mnt/cloudstack/media
```

`compose.yaml` mounts that folder at `/media` in both the bot and Jellyfin (read-only for Jellyfin), so a file the bot writes at `/media/music/mix/...` is the same path to Jellyfin. Nothing else needs setting.

If your Jellyfin container mounts the folder somewhere else, set `JELLYFIN_MEDIA_PATH` to that path, for example `JELLYFIN_MEDIA_PATH=/data/media`.

On startup, and on every sync, the bot creates any missing library and video folders before telling Jellyfin about them. `/paths` shows the mapping.

Downloads are tagged in `music/.incoming` and `videos/.incoming`, which are not inside any library, and only moved into a library folder once complete. Jellyfin never sees a half-written file.

Run both containers with the same `PUID` and `PGID` so Jellyfin can read what the bot writes.

### 2. Start Jellyfin

```sh
docker compose --profile jellyfin up -d jellyfin
```

Skip this if you already run Jellyfin. Put it on the same Docker network as the bot, or point `JELLYFIN_URL` at it.

### 3. First-run wizard

Open `http://<host>:8096` and finish the wizard in this order:

1. Language.
2. Administrator account. This is your own login.
3. Media libraries. Skip it; the bot creates them.
4. Metadata language.
5. Remote access. Allow it if users will connect from outside your network.

### 4. API key

In the Jellyfin dashboard, open **API Keys**, add a key named `feedmylibrary`, and copy it into `.env`:

```
JELLYFIN_URL=http://jellyfin:8096
JELLYFIN_PUBLIC_URL=https://jellyfin.example.com
JELLYFIN_API_KEY=<the key>
```

`JELLYFIN_URL` is how the bot reaches Jellyfin, usually the compose service name. `JELLYFIN_PUBLIC_URL` is the address users open; it is included in their login message.

### 5. Start the bot

```sh
docker compose up -d --build bot
```

The first sync creates (or adopts) the libraries and an account for every existing user. Each new user receives their login in Telegram and can immediately change their password with `/u pass <new>` or inside Jellyfin. Run `/u sync` as admin anytime to force a sync and full library scan.

## Commands

| Command | Who | Result |
|---|---|---|
| `/u` | Everyone | Your account, stats and Jellyfin login (`/u me` for admin) |
| `/u pass <new>` | Everyone | Set your own Jellyfin password (deletes your message for privacy) |
| `/u reset` | Everyone | New random Jellyfin password, sent to you |
| `/u sync` | Admin | Sync users/libraries and scan Jellyfin now |
| `/u <id> reset` | Admin | Reset a user's Jellyfin password |

`/ss` shows `jellyfin on` when the integration is configured.

## API calls used

All calls send `Authorization: MediaBrowser ..., Token="<JELLYFIN_API_KEY>"`.

| Call | Purpose |
|---|---|
| `GET /Users` | Find existing accounts |
| `POST /Users/New` | Create an account |
| `POST /Users/{id}/Policy` | Set access, disabled state |
| `DELETE /Users/{id}` | Delete a purged user's account |
| `POST /Users/Password?userId=` | Reset a password |
| `GET /Library/VirtualFolders` | Find existing libraries and their ids |
| `POST /Library/VirtualFolders` | Create a library with real-time monitoring |
| `DELETE /Library/VirtualFolders?name=` | Remove a deleted library |
| `POST /Items/{id}/Refresh` | Scan a library immediately after saving or deleting media |
| `POST /Library/Refresh` | Full library scan on manual `/jf sync` |
