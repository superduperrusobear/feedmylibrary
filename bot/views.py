from html import escape

from telegram import ForceReply, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from core.accounts import window_label
from core.models import Track
from core.storage import human_size
from core.videos import lease_label
from database import db
from database.users import User
from database.videos import Video

READY = "📝 Ready"
LOOKING_UP = "🔍 Looking up"
SAVING = "⏳ Saving"
SAVED = "✅ Saved"
FAILED = "❌ Failed"
CANCELLED = "Cancelled"
DELETED = "Deleted"
REVIEW = "⏳ Waiting for review"
REJECTED = "❌ Rejected"

TRACK_FIELDS = ("title", "artist", "album", "genre")
EDIT_FIELDS = ("artist", "title", "album", "genre", "library")
NO_CARD = "no open card"
HINT = "send a link"
CLOSED = "closed"
EMPTY = "-"
ALLOW = "allow"
DENY = "deny"
APPROVE = "approve"
REJECT = "reject"
PICK_AUDIO = "audio"
PICK_VIDEO = "video"
VIDEO_OPEN = "vopen"
VIDEO_SEND = "vsend"
VIDEO_DELETE = "vdel"
PICK = "audio or video?"
VIDEO_DOWNLOADING = "🎬 downloading video"
VIDEO_NOT_KEPT = "✅ sent, not kept"
SENDING = "sending"

MENU = [
    ("help", "commands"),
    ("s", "save card"),
    ("l", "lookup again"),
    ("c", "cancel card"),
    ("ls", "songs"),
    ("ss", "server stats"),
    ("v", "your videos"),
    ("u", "account & jellyfin"),
    ("lib", "libraries"),
]

USAGE = [
    ("<link>", "new card"),
    ("a= t= l= g= lib=", "set fields, reply to edit"),
    ("/s", "save"),
    ("/l", "lookup again"),
    ("/c", "cancel"),
    ("/d <id>", "delete song"),
    ("/ls", "recent songs"),
    ("/ls <lib>", "songs in a library"),
    ("/v", "your videos"),
    ("/u", "your account, stats & jellyfin"),
    ("/u pass <new>", "change jellyfin password"),
    ("/u reset", "random jellyfin password"),
    ("/ss", "server stats"),
    ("/lib", "libraries"),
    ("/lib <name>", "members"),
    ("/lib <name> new", "create, private"),
    ("/lib <name> new public", "create, public"),
    ("/lib <name> public", "make public"),
    ("/lib <name> private", "make private"),
    ("/lib <name> sub", "subscribe"),
    ("/lib <name> no sub", "unsubscribe"),
    ("/lib <name> kick <id>", "stop pushing, keeps listening"),
    ("/lib <name> remove <id>", "remove access entirely"),
    ("/lib <name> delete", "delete, default only empties"),
]
ADMIN_USAGE = [
    ("/i", "invite link, basic"),
    ("/i priv", "invite link, privileged"),
    ("/u", "users"),
    ("/u me", "your own details"),
    ("/u sync", "sync and scan jellyfin now"),
    ("/u <id>", "user details"),
    ("/u <id> halt", "halt indefinitely"),
    ("/u <id> halt 15d", "halt once for 15 days"),
    ("/u <id> no halt", "resume"),
    ("/u <id> quota 500M", "total storage quota (a + v)"),
    ("/u <id> no quota", "remove total quota"),
    ("/u <id> limit 15 1d", "15 downloads/day (a + v)"),
    ("/u <id> no limit", "remove download limit"),
    ("/u <id> a 50M", "max size per audio (or a no limit)"),
    ("/u <id> a quota 500M", "audio storage quota (or a no quota)"),
    ("/u <id> v / no v", "allow or remove video"),
    ("/u <id> v 50M", "max size per video (or v no limit)"),
    ("/u <id> v quota 500M", "video storage quota (or v no quota)"),
    ("/u <id> v lease 15d", "video lease: 15d, inf, default, no lease"),
    ("/u <id> basic", "make basic"),
    ("/u <id> priv", "make privileged"),
    ("/u <id> reset", "reset user's jellyfin password"),
    ("/u <id> purge", "delete user and files"),
    ("/lease 4h", "default lease"),
    ("/lease no", "default: send only"),
    ("/paths", "where everything is stored"),
    ("/cookies [site]", "list or attach cookies.txt (no [site] removes)"),
    ("/max 250M", "review larger downloads"),
    ("/max no", "no review"),
    ("/pm <text>", "message everyone"),
    ("/log [id]", "audit log"),
]


def _html(text: str) -> dict:
    return {"text": text, "parse_mode": ParseMode.HTML}


def _mono(text: str) -> str:
    return f"<code>{escape(text)}</code>"


def _pairs(rows) -> str:
    width = max(len(key) for key, _ in rows)
    return "\n".join(f"{key.ljust(width)}  {value}" for key, value in rows)


def _columns(header, rows) -> str:
    table = [header, *[[str(cell) for cell in row] for row in rows]]
    widths = [max(len(row[i]) for row in table) for i in range(len(header))]
    return "\n".join("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in table)


def _time(timestamp: str | None) -> str:
    return timestamp[5:16] if timestamp else EMPTY


def _length(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}" if seconds else EMPTY


def _approx(size: int) -> str:
    return f"~{human_size(size)}" if size else EMPTY


def song(track: Track) -> str:
    return f"{track.artist or '?'} - {track.title or '?'}"


def help_text(user: User | None, telegram_id: int) -> dict:
    if user is None:
        return {"text": f"not registered, ask for an invite link\nid {telegram_id}"}
    rows = USAGE + ADMIN_USAGE if user.admin else USAGE
    return _html(_mono(_pairs(rows)))


def welcome(user: User) -> dict:
    return {"text": f"welcome {user.name}, send a link"}


def card(track: Track, status: str, library: str, extra=()) -> dict:
    rows = [(key, getattr(track, key) or EMPTY) for key in TRACK_FIELDS]
    rows += [("length", _length(track.duration)), ("size", _approx(track.size))]
    rows += [("library", library), ("lookup", track.lookup or EMPTY), *extra]
    parts = [f"<b>{escape(status)}</b>", _mono(_pairs(rows)), f'<a href="{escape(track.source_url)}">source</a>']
    return {"caption": "\n".join(parts), "parse_mode": ParseMode.HTML}


def error_text(error) -> dict:
    return {"text": f"❌ {error}"}


def waiting(text: str) -> dict:
    return {"text": f"⏳ {text}"}


def request_text(requester: str, library: str) -> dict:
    return {"text": f"{requester} wants to push to {library}"}


def decided_text(requester: str, library: str, allowed: bool) -> dict:
    return {"text": f"{'allowed' if allowed else 'denied'} {requester} pushing to {library}"}


def decision_text(owner: str, library: str, allowed: bool) -> dict:
    if allowed:
        return {"text": f"✅ {owner} allowed you to push to {library}"}
    return {"text": f"❌ {owner} denied pushing to {library}"}


def members_text(library, rows: list[dict]) -> dict:
    header = _pairs([("library", library.name), ("vis", "public" if library.public else "private")])
    return _html(_mono(header) + "\n" + _mono(_columns(["USER", "ACCESS"], [[r["name"], r["role"]] for r in rows])))


def libraries_text(rows: list[dict]) -> dict:
    if not rows:
        return done("no libraries")
    return _html(
        _mono(
            _columns(
                ["NAME", "OWNER", "ACCESS", "VIS", "SONGS"],
                [[r["name"], r["owner"], r["role"] or EMPTY, "public" if r["public"] else "private", r["songs"]] for r in rows],
            )
        )
    )


def done(text: str) -> dict:
    return {"text": text}


def songs_text(rows: list[dict]) -> dict:
    if not rows:
        return done("no songs yet")
    return _html(_mono(_columns(["ID", "SONG", "LIBRARY", "BY"], [[r["id"], song(r["track"]), r["library"], r["user"]] for r in rows])))


def _storage(row: dict) -> str:
    used = human_size(row["used_bytes"])
    return f"{used} / {human_size(row['quota_bytes'])}" if row["quota_bytes"] else used


def _state(row: dict) -> str:
    if row["purged_at"]:
        return "purged"
    until = row["halted_until"]
    if not row["revoked_at"] or (until and until <= db.now()):
        return "active"
    return f"halted until {_time(until)}" if until else "halted"


def _limit(row: dict) -> str:
    if not row["limit_count"]:
        return EMPTY
    return f"{row['limit_count']} / {window_label(row['limit_seconds'])}"


def users_text(rows: list[dict]) -> dict:
    return _html(
        _mono(
            _columns(
                ["ID", "NAME", "ROLE", "STATE", "USED", "DL"],
                [[r["id"], r["name"], r["role"], _state(r), _storage(r), r["downloads"]] for r in rows],
            )
        )
    )


def _jellyfin_status(row: dict, url: str) -> str:
    if row["role"] == "admin":
        return url or EMPTY
    suffix = row["name"] if row.get("jellyfin_id") else ("purged" if row["purged_at"] else "pending")
    return f"{url} ({suffix})" if url else suffix


def user_text(row: dict, jellyfin_url: str = "") -> dict:
    rows = [
        ("id", str(row["id"])),
        ("name", row["name"]),
        ("role", row["role"]),
        ("state", _state(row)),
        ("storage", _storage(row)),
        ("limit", _limit(row)),
        ("audio", _audio_access(row)),
        ("video", _video_access(row)),
    ]
    if jellyfin_url:
        rows.append(("jellyfin", _jellyfin_status(row, jellyfin_url)))
    rows += [
        ("downloads", str(row["downloads"])),
        ("deleted", str(row["deleted"])),
        ("failed", str(row["failed"])),
        ("last", _time(row["last_active"])),
    ]
    return _html(_mono(_pairs(rows)))


def log_text(rows: list[dict]) -> dict:
    if not rows:
        return done("log is empty")
    return _html(
        _mono(_columns(["TIME", "USER", "ACTION", "TARGET"], [[_time(r["created_at"]), r["name"] or "?", r["action"], r["target"]] for r in rows]))
    )


def invite_text(bot_username: str, token: str) -> dict:
    return {"text": f"https://t.me/{bot_username}?start={token}"}


def _button(label: str, action: str, job_id: int) -> InlineKeyboardButton:
    return InlineKeyboardButton(label, callback_data=f"{action}:{job_id}")


def request_controls(request_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[_button("✅ Allow", ALLOW, request_id), _button("❌ Deny", DENY, request_id)]])


def review_text(user: str, track: Track) -> dict:
    rows = [("user", user), ("song", song(track)), ("length", _length(track.duration)), ("size", _approx(track.size))]
    return _html("\n".join(["<b>review</b>", _mono(_pairs(rows)), f'<a href="{escape(track.source_url)}">source</a>']))


def reviewed_text(user: str, track: Track, approved: bool) -> dict:
    return {"text": f"{'approved' if approved else 'rejected'} {song(track)} for {user}"}


def review_controls(job_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[_button("✅ Approve", APPROVE, job_id), _button("❌ Reject", REJECT, job_id)]])


def _audio_access(row: dict) -> str:
    parts = []
    if row.get("audio_max_bytes"):
        parts.append(f"max {human_size(row['audio_max_bytes'])}")
    if row.get("audio_quota_bytes"):
        parts.append(f"quota {human_size(row['audio_quota_bytes'])}")
    return ", ".join(parts) or EMPTY


def _video_access(row: dict) -> str:
    if row["role"] != "admin" and not row["video_enabled"]:
        return "off"
    lease = "default" if row["video_lease_seconds"] is None else lease_label(row["video_lease_seconds"])
    parts = ["on", f"lease {lease}"]
    if row.get("video_max_bytes"):
        parts.append(f"max {human_size(row['video_max_bytes'])}")
    if row.get("video_quota_bytes"):
        parts.append(f"quota {human_size(row['video_quota_bytes'])}")
    return ", ".join(parts)


def _expiry(video: Video) -> str:
    return "never" if video.expires_at is None else f"{_time(video.expires_at)} UTC"


def video_card(video: Video) -> dict:
    rows = [("title", video.title), ("size", human_size(video.size)), ("expires", _expiry(video))]
    return _html(f"<b>🎬 Video</b>\n{_mono(_pairs(rows))}")


def video_deleted(video: Video) -> str:
    return f"deleted {video.title}"


def videos_list(stored: list[Video]) -> dict:
    return {"text": f"{len(stored)} videos" if stored else "no videos"}


def videos_buttons(stored: list[Video]) -> InlineKeyboardMarkup | None:
    if not stored:
        return None
    return InlineKeyboardMarkup(
        [[_button(f"{v.title[:40]} · {human_size(v.size)} · {_expiry(v)}", VIDEO_OPEN, v.id)] for v in stored]
    )


def video_controls(video_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[_button("📥 Send", VIDEO_SEND, video_id), _button("🗑 Delete", VIDEO_DELETE, video_id)]])


def pick_controls(key: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[_button("🎵 Audio", PICK_AUDIO, key), _button("🎬 Video", PICK_VIDEO, key)]])


def controls(job_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [_button("✅ Save", "save", job_id), _button("🔄 Lookup", "lookup", job_id), _button("✖ Cancel", "cancel", job_id)],
            [_button("🎤 Artist", "edit_artist", job_id), _button("🎵 Title", "edit_title", job_id), _button("💿 Album", "edit_album", job_id)],
            [_button("🏷 Genre", "edit_genre", job_id), _button("📁 Library", "edit_library", job_id)],
        ]
    )


def edit_prompt(field: str, current: str = "", writable: list[str] | None = None) -> dict:
    cur = f" (current: {current})" if current else ""
    if field == "library":
        extra = f"\nyours: {', '.join(writable)}" if writable else ""
        placeholder = "library name"
        text = f"Send library name{cur}{extra}"
    else:
        placeholder = f"new {field} (or - to clear)"
        text = f"Send new {field}{cur} — or - to clear"
    return {"text": text, "reply_markup": ForceReply(selective=True, input_field_placeholder=placeholder)}


def server_text(stats: dict, max_size: int | None, lease: int, jellyfin: bool) -> dict:
    last = stats["last"]
    rows = [
        ("users", str(stats["users"])),
        ("libraries", str(stats["libraries"])),
        ("songs", str(stats["songs"])),
        ("downloads", str(stats["downloads"])),
        ("storage", human_size(stats["storage"])),
        ("last", song(last["track"]) if last else EMPTY),
        ("last by", f"{last['user']} {_time(last['at'])}" if last else EMPTY),
        ("admin", stats["admin"] or EMPTY),
        ("max size", human_size(max_size) if max_size else "none"),
        ("video lease", lease_label(lease) if lease else "disabled"),
        ("limited", f"{stats['limited']} users"),
        ("jellyfin", "on" if jellyfin else "off"),
    ]
    return _html("\n".join(["<b>server</b>", _mono(_pairs(rows))]))


def jellyfin_login(url: str, name: str, password: str) -> dict:
    rows = [("url", url or EMPTY), ("user", name)]
    return _html(
        f"<b>jellyfin</b>\n{_mono(_pairs(rows))}\npassword <code>{escape(password)}</code>\n"
        f"change anytime: <code>/u pass &lt;new&gt;</code>"
    )


def jellyfin_synced(result) -> dict:
    rows = [
        ("accounts made", str(len(result.created))),
        ("accounts deleted", str(result.users_deleted)),
        ("access updated", str(result.policies_updated)),
        ("libraries added", str(result.libraries_added)),
        ("libraries removed", str(result.libraries_removed)),
    ]
    conflicts = "".join(f"\n⚠ {escape(conflict)}" for conflict in result.conflicts)
    return _html(f"<b>jellyfin synced</b>\n{_mono(_pairs(rows))}{conflicts}")


def paths_text(rows: list[tuple[str, str]], problems: list[str]) -> dict:
    status = "\n".join(f"❌ {escape(problem)}" for problem in problems) or "✅ all writable"
    return _html(f"<b>paths</b>\n{_mono(_pairs(rows))}\n{status}")


def cookies_text(rows: list[tuple[str, int]]) -> dict:
    if not rows:
        return done("no cookies loaded — send a Netscape .txt file with caption /cookies [site]")
    return _html("<b>cookies</b>\n" + _mono(_pairs([(name, f"{count} entries") for name, count in rows])))
