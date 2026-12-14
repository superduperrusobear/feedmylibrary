# Jellyfin integration

The bot keeps a Jellyfin server in step with its own users and libraries. Every bot user gets a Jellyfin account, and each account can see exactly the libraries that user can see in the bot.

## What gets synced

| Bot | Jellyfin |
|---|---|
| Library `mix` | Music library `mix` at `/media/music/mix` |
| User with video access | Home videos library `<user> videos` at `JELLYFIN_VIDEO_PATH/<user>` |
| New user (`/start <invite>`) | Account with the same name and a random password, sent to the user once in Telegram. The Jellyfin user id is stored against the bot user |
| Owner, pusher or subscriber of a library | That library is enabled in the account's access list |
| `/lib <name> kick <id>` | Nothing; kick only stops pushing, the user still listens |
| Unsubscribed, `/lib <name> remove <id>`, library deleted | Access removed, library removed |
| `/u <id> halt` | Account disabled |
| `/u <id> no halt` | Account enabled |
| `/u <id> purge` | Account deleted |

Sync runs at startup, after every command that changes something, and every 5 minutes. It is idempotent: it compares what Jellyfin has with what the bot expects and only changes the difference. If Jellyfin is down, the bot keeps working and catches up on the next sync.

What the sync never touches:

- Jellyfin administrator accounts. The bot admin is expected to use their own Jellyfin admin account.
- Libraries whose folders are outside `JELLYFIN_MUSIC_PATH` and `JELLYFIN_VIDEO_PATH`, such as your own Movies or TV libraries.

Managed accounts have `EnableAllFolders` off, content deletion off, and are never administrators; the bot's `privileged` role does not make anyone a Jellyfin admin.

New accounts are locked down before the login is sent. Jellyfin gives new accounts access to every library by default, so the bot sets the access list right after creating the account, and if that fails it deletes the account again. The next sync retries; the invite is not used up a second time and no duplicate account is made.

Existing accounts are linked by the stored Jellyfin user id, or by name the first time. A non-admin Jellyfin account that already has a bot user's name is taken over and locked down to that user's libraries.

## Setup with Docker

Jellyfin only supports Docker on Linux hosts.

### 1. Paths

Everything lives in one host folder:

```
/mnt/cloudstack/media/music/<library>/<Artist>/<Album>/<Song>
/mnt/cloudstack/media/videos/<user>/<Video>
/mnt/cloudstack/media/.versions/...
```

In `.env`:

```
MEDIA_DIR=/mnt/cloudstack/media
```

`compose.yaml` mounts that folder at `/media` in both the bot and Jellyfin (read-only for Jellyfin), so a file the bot writes at `/media/music/mix/...` is the same path to Jellyfin. Nothing else needs setting.

If your Jellyfin container mounts the folder somewhere else, set `JELLYFIN_MEDIA_PATH` to that path, for example `JELLYFIN_MEDIA_PATH=/data/media`. `JELLYFIN_MUSIC_PATH` and `JELLYFIN_VIDEO_PATH` exist for unusual layouts and override everything.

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

The first sync creates the libraries and an account for every existing user. Each user receives their login in Telegram. Run `/jf sync` as admin to force a sync and see what changed.

## Commands

| Command | Who | Result |
|---|---|---|
| `/jf` | Everyone | Your Jellyfin address and username |
| `/jf reset` | Everyone | New password, sent to you |
| `/jf sync` | Admin | Sync now and show what changed |

`/ss` shows `jellyfin on` when the integration is configured.

## Name clashes

The first time a bot user is synced, an existing non-admin Jellyfin account with the same name is linked instead of creating a new one, and from then on it is found by its stored id even if renamed. Rename such an account first if it should not be taken over.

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
