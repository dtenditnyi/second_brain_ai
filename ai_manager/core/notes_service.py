"""Editing notes through the single vault writer (Round 4 / G-D2…D5).

Every change goes through ``vault_writer.vault_apply`` (lock → pull → operation →
commit "notes: … via site" → push, re-applied on a rejected push) and re-indexes
only the changed notes in Chroma. Only ``.md`` files inside the vault can be
written (attachments are read-only); ``.git/`` and ``.obsidian/`` never.

Conflicts: the editor sends the SHA-256 of the text it opened (``base_sha``). If
the file changed meanwhile, nothing is overwritten: ``NoteConflict`` carries the
current text and a diff. Offline saves go to ``VaultOutbox`` (kind "note"); when
they are flushed and the file changed meanwhile, the user's text is written to a
"(конфликт …)" copy next to the note — nothing is lost.
"""
from __future__ import annotations

import datetime as _dt
import difflib
import hashlib
import logging
import os
import re
import unicodedata
from pathlib import Path, PurePosixPath

from django.conf import settings as dj_settings
from django.utils import timezone

from . import frontmatter as fm
from . import tasks_md
from .vault_writer import UnsafePath, VaultError, safe_path, vault_apply, vault_read

logger = logging.getLogger("core.notes")

TEMPLATES_DIR = "99 - Templates"
MOC_DIR = "00 - Maps of content"
DEFAULT_MOC = "Главная (Home)"
SKIP_DIRS = {".git", ".obsidian", ".trash"}
_BAD_TITLE = re.compile(r'[\\/<>:"|?*\x00-\x1f#^\[\]]')


class NoteError(Exception):
    """Bad input or a missing/existing note (HTTP 400/404)."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class NoteConflict(Exception):
    def __init__(self, current_content, current_sha, diff):
        super().__init__("Заметка изменилась после открытия.")
        self.current_content, self.current_sha, self.diff = current_content, current_sha, diff


def sha(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def diff_text(old, new, path="note.md"):
    return "".join(difflib.unified_diff(
        (old or "").splitlines(keepends=True), (new or "").splitlines(keepends=True),
        fromfile=f"a/{path}", tofile=f"b/{path}"))


def md_path(root, rel):
    """Validated absolute path of a Markdown note (attachments are read-only)."""
    if not isinstance(rel, str) or not rel.lower().endswith(".md"):
        raise NoteError("Изменять можно только заметки .md (вложения — только чтение).")
    try:
        return safe_path(root, rel)
    except UnsafePath as error:
        raise NoteError(str(error)) from None


def _fold(name):
    return unicodedata.normalize("NFC", name).casefold()


def disk_rel(root, rel):
    """``rel`` as it is spelled on disk. A request names a note the way Obsidian resolves it — NFC,
    whatever the letter case — while the file may be stored under an NFD name (iOS / isomorphic-git
    clients, R4.5) or with other capitals. Every segment that is not there exactly is matched to a
    sibling that is the same after NFC + casefold. So a new note lands in the existing folder, and
    a «new» name that differs from an existing note only by case IS that note: two such files on
    the Linux server are one file in a Windows / macOS clone, where the pull would overwrite the
    owner's note. A part that exists nowhere (a really new note) stays as given."""
    current, parts = Path(root), []
    for part in rel.split("/"):
        try:
            names = os.listdir(current)
        except OSError:                         # not there (yet), or not a folder
            names = []
        if part not in names:
            wanted = _fold(part)
            part = next((name for name in sorted(names) if _fold(name) == wanted), part)
        parts.append(part)
        current = current / part
    return "/".join(parts)


def note_on_disk(root, rel):
    """(``rel`` as spelled on disk, its validated absolute path) — see ``disk_rel``."""
    md_path(root, rel)
    real = disk_rel(root, rel)
    return real, md_path(root, real)


def _norm(rel):
    return str(PurePosixPath(str(rel).replace("\\", "/")))


def _read(path):
    return path.read_bytes().decode("utf-8") if path.exists() else None


def _reindex(user, changed=(), removed=()):
    """Update the vector index for these notes only; never breaks a save."""
    try:
        from . import rag_engine
        rag_engine.reindex_notes(user, list(changed), list(removed))
    except Exception as error:  # pragma: no cover - logged, the note is saved anyway
        logger.warning("Re-index failed: %s.", type(error).__name__)


# --------------------------------------------------------------------------- listing

def _local_root(user):
    """The user's clone (pulled when missing), used for read-only listings."""
    from .paths import get_user_paths
    root = Path(get_user_paths(user)["notes_dir"])
    if not (root / ".git").exists():
        vault_read(user, lambda r: None)
    return root


def _walk_md(root):
    # Symlinks are never followed: a link committed to the repo could point outside the vault
    # (another user's clone, server files) and leak it into search / Dataview / graph.
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(current, d)))
        for name in sorted(files):
            if name.lower().endswith(".md"):
                full = Path(current) / name
                if full.is_symlink():
                    continue
                yield full.relative_to(root).as_posix(), full


def _aliases(text):
    match = re.match(r"---\r?\n(.*?)\r?\n---", text or "", re.S)
    if not match:
        return []
    body = match.group(1)
    inline = re.search(r"(?m)^aliases:\s*\[(.*?)\]\s*$", body)
    if inline:
        return [a.strip().strip("'\"") for a in inline.group(1).split(",") if a.strip()]
    block = re.search(r"(?m)^aliases:\s*\n((?:\s*-\s*.+\n?)+)", body)
    if block:
        return [line.strip()[1:].strip().strip("'\"") for line in block.group(1).splitlines() if line.strip()]
    return []


def note_names(user):
    root = _local_root(user)
    notes = []
    for rel, full in _walk_md(root):
        if rel.startswith(TEMPLATES_DIR + "/"):
            continue
        try:
            text = full.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        notes.append({"name": PurePosixPath(rel).stem, "path": rel, "aliases": _aliases(text)})
    return notes


def meta(user):
    root = _local_root(user)
    folders = [""]
    for current, dirs, _files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for d in dirs:
            folders.append((Path(current) / d).relative_to(root).as_posix())
    templates = sorted(PurePosixPath(rel).stem for rel, _ in _walk_md(root) if rel.startswith(TEMPLATES_DIR + "/"))
    mocs = sorted(PurePosixPath(rel).stem for rel, _ in _walk_md(root) if rel.startswith(MOC_DIR + "/"))
    return {"folders": sorted(set(folders)), "templates": templates, "mocs": mocs}


# --------------------------------------------------------------------------- read / save

def read_note(user, rel):
    rel = _norm(rel)

    def reader(root):
        if not rel.lower().endswith(".md"):
            raise NoteError("Открыть в редакторе можно только заметку .md.")
        text = _read(note_on_disk(root, rel)[1])
        if text is None:
            raise NoteError("Заметка не найдена.", status=404)
        return {"path": rel, "content": text, "sha": sha(text)}

    return vault_read(user, reader)


def _save_operation(rel, content, base_sha):
    def operation(root):
        real, path = note_on_disk(root, rel)
        current = _read(path)
        current_sha = sha(current) if current is not None else None
        if current == content:                 # already saved (resend after a lost response): not a conflict
            return [], {"sha": current_sha}
        if (base_sha or None) != current_sha:
            raise NoteConflict(current or "", current_sha, diff_text(current or "", content, rel))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
        return [real], {"sha": sha(content)}
    return operation


def save_note(user, rel, content, base_sha, queue_offline=True):
    """Save the editor text. Raises NoteConflict / NoteError; offline → queued."""
    rel = _norm(rel)
    if not isinstance(content, str):
        raise NoteError("Текст заметки должен быть строкой.")
    md_path(Path("/tmp/vault-check"), rel)          # validate before touching git
    from .models import VaultOutbox

    def queue(message):
        VaultOutbox.objects.create(user=user, kind="note", last_error=message[:500],
                                   op={"op": "save", "path": rel, "content": content, "base_sha": base_sha})
        # The next save of the editor builds on this text: its base is this sha, and the queue
        # applies the saves in order, so a chain of offline saves is not a conflict (R4.5).
        return {"sha": sha(content), "queued": True}

    if queue_offline and _pending_saves(user, rel):
        try:
            flush_outbox(user)
        except Exception as error:             # noqa: BLE001 — keep the order: queue behind the pending saves
            logger.info("Outbox flush before save failed: %s", type(error).__name__)
        stuck = _stuck_save(user, rel)
        if stuck is not None:                  # not silently «queued» behind a save that cannot go (review R5)
            raise NoteError("Предыдущее офлайн-сохранение этой заметки не отправлено: "
                            f"{stuck.last_error[len(STUCK_PREFIX):]} Скопируйте текст и обратитесь к администратору.",
                            status=409)
        if _pending_saves(user, rel):
            return queue("waiting for earlier offline saves")
    try:
        result = vault_apply(user, _save_operation(rel, content, base_sha), f"notes: edit {rel} via site")
    except VaultError as error:
        if error.kind == "offline" and queue_offline:
            return queue(error.message)
        raise
    _reindex(user, changed=[rel])
    return {**result, "queued": False}


def _pending_saves(user, rel):
    from .models import VaultOutbox
    return any(row.op.get("path") == rel for row in VaultOutbox.objects.filter(user=user, kind="note"))


STUCK_PREFIX = "stuck: "


def _stuck_save(user, rel):
    from .models import VaultOutbox
    return next((row for row in VaultOutbox.objects.filter(user=user, kind="note", last_error__startswith=STUCK_PREFIX)
                 if row.op.get("path") == rel), None)


def flush_outbox(user):
    """Send the owner's queued offline note saves (see ``_flush_outbox``). They are the owner's own
    writes whoever triggers the flush — e.g. a task tool of the MCP connector syncing the tasks
    note — so a caller's ``CHANGE_GUARD`` does not apply to them."""
    from . import vault_writer
    guard = vault_writer.CHANGE_GUARD.set(None)
    try:
        return _flush_outbox(user)
    finally:
        vault_writer.CHANGE_GUARD.reset(guard)


def _flush_outbox(user):
    """Send queued offline note saves in order; a save whose base changed becomes a conflict copy.

    Offline / locked → stop and keep everything (retried later). Any other failure marks the row
    «stuck» and blocks only later saves of the SAME note (they must stay in order); other notes go on
    (review R5). Returns False only when stopped by offline / locked. A chain of saves built on a conflicting one
    updates that one conflict copy instead of making a copy per save."""
    from .models import VaultOutbox
    blocked, copies = set(), {}
    for row in VaultOutbox.objects.filter(user=user, kind="note").order_by("id"):
        op = row.op
        path = op.get("path")
        if path in blocked:
            continue
        try:
            chained = copies.get(path)
            if chained and op.get("base_sha") == chained[1]:
                save_note(user, chained[0], op["content"], chained[1], queue_offline=False)
                copies[path] = (chained[0], sha(op["content"]))
            else:
                try:
                    save_note(user, path, op["content"], op.get("base_sha"), queue_offline=False)
                    copies.pop(path, None)
                except NoteConflict:
                    copies[path] = (_create_conflict_copy(user, path, op["content"]), sha(op["content"]))
        except VaultError as error:
            if error.kind in ("offline", "locked"):
                VaultOutbox.objects.filter(pk=row.pk).update(attempts=row.attempts + 1, last_error=error.message[:500])
                return False
            failure = error.message
        except (NoteError, NoteConflict, ValueError, TypeError) as error:
            failure = str(error)
        else:
            row.delete()
            continue
        logger.warning("Outbox save stuck: path_len=%s error=%s", len(path or ""), failure[:120])
        VaultOutbox.objects.filter(pk=row.pk).update(attempts=row.attempts + 1,
                                                     last_error=(STUCK_PREFIX + failure)[:500])
        blocked.add(path)
    return True


def _conflict_copy_path(rel):
    p = PurePosixPath(rel)
    stamp = timezone.localtime().strftime("%Y-%m-%d %H%M")
    return str(p.with_name(f"{p.stem} (конфликт {stamp}){p.suffix}"))


def _create_conflict_copy(user, rel, content):
    """Save ``content`` as a new conflict copy next to ``rel``; a free name is picked inside the
    lock (two copies in one minute get « 2», « 3»…), and an identical copy is reused, so the outbox
    never stalls on «already exists» and a retried flush does not write the copy twice (R4.5)."""
    base = PurePosixPath(_conflict_copy_path(rel))

    def operation(root):
        for n in range(1, 100):
            candidate = str(base) if n == 1 else str(base.with_name(f"{base.stem} {n}{base.suffix}"))
            path = md_path(root, candidate)
            if path.exists():
                if _read(path) == content:
                    return [], candidate
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode("utf-8"))
            return [candidate], candidate
        raise NoteError("Слишком много конфликтных копий.")
    copy = vault_apply(user, operation, f"notes: conflict copy of {rel} (offline edit)")
    _reindex(user, changed=[copy])
    return copy


def _check_base(path, rel, base_sha):
    """Delete / rename from the editor send the sha the page showed: refuse if the note changed since."""
    if base_sha:
        current = _read(path) or ""
        if sha(current) != base_sha:
            raise NoteConflict(current, sha(current), diff_text(current, current, rel))


def create_raw(user, rel, content, message):
    def operation(root):
        real, path = note_on_disk(root, rel)
        if path.exists():
            raise NoteError("Такая заметка уже есть.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
        return [real], real
    result = vault_apply(user, operation, message)
    _reindex(user, changed=[result])
    return result


# --------------------------------------------------------------------------- create

def _validate_title(title):
    title = unicodedata.normalize("NFC", " ".join(str(title or "").split()))     # new names are always NFC (R4.5)
    if not title or len(title) > 150 or _BAD_TITLE.search(title) or title.rstrip(" .") != title or title.startswith("."):
        raise NoteError("Недопустимое название заметки (без / \\ : * ? \" < > | # ^ [ ] и точки в конце).")
    return title


def _validate_folder(folder):
    folder = unicodedata.normalize("NFC", _norm(folder or "")).strip("/")
    if folder in ("", "."):
        return ""
    for part in folder.split("/"):
        if part in ("", ".", "..") or part.casefold().rstrip(" .") in SKIP_DIRS or part.startswith("."):
            raise NoteError("Недопустимая папка.")
    return folder


_TP_DATE = re.compile(r"<%[-_]?\s*tp\.date\.now\(\s*(?:([\"'])(.*?)\1)?\s*\)\s*[-_]?%>")
_TP_TITLE = re.compile(r"<%[-_]?\s*tp\.file\.title\s*[-_]?%>")


def _format_moment(fmt, day):
    """Tiny subset of moment.js formats used in templates (YYYY, YY, MM, M, DD, D, ww, w, HH, mm)."""
    if not fmt:
        return day.isoformat()
    week = day.isocalendar()[1]
    hour, minute = (day.hour, day.minute) if hasattr(day, "hour") else (0, 0)
    tokens = {"YYYY": f"{day.year:04d}", "YY": f"{day.year % 100:02d}", "MM": f"{day.month:02d}",
              "DD": f"{day.day:02d}", "M": str(day.month), "D": str(day.day),
              "ww": f"{week:02d}", "w": str(week), "HH": f"{hour:02d}", "mm": f"{minute:02d}"}
    return re.sub(r"YYYY|YY|MM|DD|HH|mm|ww|M|D|w", lambda m: tokens[m.group(0)], fmt)


def render_template(text, title, today):
    """Templater is NOT executed: only tp.date.now(...) and tp.file.title are filled in."""
    text = _TP_DATE.sub(lambda m: _format_moment(m.group(2), today), text)
    return _TP_TITLE.sub(title, text)


def default_note(title, tags, today, content="", moc=DEFAULT_MOC, note_type="note", status="active", aliases=(),
                 dedupe=False):
    """The vault's standard note. ``dedupe``: an H1 that opens ``content`` and a «🔗 …» line that ends
    it are kept instead of adding the title / MOC line a second time."""
    lines = [line for line in content.splitlines() if line.strip()] if dedupe else []
    has_h1 = bool(lines) and lines[0].startswith("# ")
    has_moc = bool(lines) and lines[-1].lstrip().startswith("🔗") and "[[" in lines[-1]
    body = (f"---\ntags: [{', '.join(tags)}]\ntype: {note_type}\nstatus: {status}\ndate: {today.isoformat()}\n"
            f"aliases: {fm.render_value(list(aliases))}\n---\n")
    if has_h1:
        content = content.lstrip("\n")
    else:
        body += f"# {title}\n\n"
    if content:
        body += content.rstrip() + "\n\n"
    return body.rstrip("\n") + "\n" if has_moc else body + f"🔗 [[{moc or DEFAULT_MOC}]]\n"


_HEADER_WORD = re.compile(r"[\w-]{1,40}")


def _header_word(value, default, field):
    value = str(value or "").strip() or default
    if not _HEADER_WORD.fullmatch(value):
        raise NoteError(f"{field}: одно слово до 40 символов (буквы, цифры, «-», «_»).")
    return value


def _ready_frontmatter_tags(content):
    """Tags of a note that comes with its own frontmatter; NoteError unless the frontmatter is
    closed and is a valid YAML mapping."""
    import yaml
    if re.match(r"---\r?\n---[ \t]*(\r?\n|\Z)", content):           # an empty frontmatter is a closed one
        return []
    found = fm.split(content)
    if found is None:
        raise NoteError("content начинается с «---», но frontmatter не закрыт строкой «---».")
    try:
        meta = yaml.safe_load(found[0])
    except yaml.YAMLError as error:
        raise NoteError(f"frontmatter не разбирается как YAML: {getattr(error, 'problem', None) or 'ошибка'}.") from None
    if meta is not None and not isinstance(meta, dict):
        raise NoteError("frontmatter должен быть набором строк «ключ: значение».")
    names = []
    for key, tags in (meta or {}).items():
        if str(key).lower() not in ("tags", "tag") or tags is None:        # Obsidian reads all these spellings
            continue
        # plain strings only: a nested structure (YAML anchors) could be huge once turned into text
        if not isinstance(tags, str) and not (isinstance(tags, list) and all(isinstance(tag, str) for tag in tags)):
            raise NoteError("tags во frontmatter: список строк.")
        names += fm.tags_of({"tags": tags})
    return names


def create_note(user, folder, title, template=None, tags=None, moc=None, content="", today=None,
                note_type=None, status=None, aliases=None, as_is=False, dedupe=False):
    """Create ``<folder>/<title>.md`` (optionally from ``99 - Templates/<template>.md``).

    ``as_is``: a ``content`` that opens with frontmatter is the whole note — checked (closed
    frontmatter, allowed tags) and written unchanged. ``dedupe``: see ``default_note``.
    """
    title = _validate_title(title)
    folder = _validate_folder(folder)
    ready = as_is and re.match(r"---\r?\n", content) is not None      # a first line that is exactly «---»
    if ready:
        tasks_md.validate_tags(_ready_frontmatter_tags(content))
    note_type, status = _header_word(note_type, "note", "note_type"), _header_word(status, "active", "status")
    tags = tasks_md.validate_tags(tags or [])
    today = today or timezone.localdate()
    rel = f"{folder}/{title}.md" if folder else f"{title}.md"
    if template:
        template = _validate_title(template)          # a plain file name inside 99 - Templates

    def operation(root):
        real, path = note_on_disk(root, rel)
        if path.exists():
            raise NoteError("Такая заметка уже есть.")
        if template:
            tpl = md_path(root, f"{TEMPLATES_DIR}/{template}.md")
            source = _read(tpl)
            if source is None:
                raise NoteError("Шаблон не найден.", status=404)
            text = render_template(source, title, today)
            if content:
                text = text.rstrip("\n") + "\n\n" + content.rstrip() + "\n"
            if moc:
                text = text.rstrip("\n") + f"\n\n🔗 [[{moc}]]\n"
        elif ready:
            text = content
        else:
            text = default_note(title, tags, today, content, moc or DEFAULT_MOC, note_type, status, aliases or (), dedupe)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return [real], real

    result = vault_apply(user, operation, f"notes: create {rel} via site")
    _reindex(user, changed=[result])
    return result


# --------------------------------------------------------------------------- append (agent/API)

def insert_before_moc(text, entry):
    """Append, keeping a trailing «🔗 [[MOC]]» line last."""
    body = text if text.endswith("\n") or not text else text + "\n"
    lines = body.splitlines(keepends=True)
    tail = len(lines)
    while tail and not lines[tail - 1].strip():
        tail -= 1
    if tail and lines[tail - 1].lstrip().startswith("🔗"):
        head = "".join(lines[: tail - 1]).rstrip("\n")
        return (head + "\n" if head else "") + entry + "\n" + "".join(lines[tail - 1:])
    return body + entry


_ATX = re.compile(r"^(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_FENCE_LINE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")


def _append_under_heading(text, heading, entry):
    """``text`` with ``entry`` at the end of the section that ``heading`` opens. The heading must
    match exactly one heading of the note (by its text; by its level too when given as «## …»)."""
    wanted = heading.strip()
    level, name = len(wanted) - len(wanted.lstrip("#")), wanted.lstrip("#").strip()
    lines = text.splitlines(keepends=True)
    start = 0
    if lines and lines[0].strip() == "---":            # «# …» inside the frontmatter is a YAML comment
        start = next((i + 1 for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
    heads, fence = [], ""
    for i in range(start, len(lines)):
        line = lines[i].rstrip("\r\n")
        mark = _FENCE_LINE.match(line)
        if fence:                           # inside a code block: only its own kind of fence closes it
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) and not mark.group(2).strip():
                fence = ""
        elif mark and not (mark.group(1)[0] == "`" and "`" in mark.group(2)):
            fence = mark.group(1)
        elif match := _ATX.match(line):
            heads.append((i, len(match.group(1)), match.group(2).strip()))
    hits = [h for h in heads if h[2] == name and level in (0, h[1])]
    if len(hits) != 1:
        known = "; ".join("#" * depth + " " + title for _i, depth, title in heads[:40]) or "none"
        raise NoteError(f"heading «{wanted}»: found {len(hits)} times in the note (must be exactly once); "
                        f"nothing was written. Headings of the note: {known}")
    at, depth, _ = hits[0]
    end = next((i for i, lvl, _n in heads if i > at and lvl <= depth), len(lines))
    section, rest = "".join(lines[:end]), "".join(lines[end:])
    if not rest:
        return insert_before_moc(section, entry)
    return section.rstrip("\r\n") + "\n" + entry + "\n" + rest


def append_to_note(user, rel, text, message=None, before_moc=False, heading=None, already=None):
    """Append ``text`` to the very end; ``before_moc``: before a trailing «🔗 …» line;
    ``heading``: at the end of that section (see ``_append_under_heading``).
    ``already(root)`` true = an earlier try of this request is in the vault already: write nothing."""
    rel = _norm(rel)
    if not isinstance(text, str) or not text.strip():
        raise NoteError("Пустой текст.")
    entry = text.rstrip("\n") + "\n"

    def operation(root):
        if already and already(root):
            return [], rel
        real, path = note_on_disk(root, rel)
        current = _read(path)
        if current is None:
            raise NoteError("Заметка не найдена.", status=404)
        if heading:
            new = _append_under_heading(current, heading, entry)
        elif before_moc:
            new = insert_before_moc(current, entry)
        else:
            new = (current if current.endswith("\n") or not current else current + "\n") + entry
        path.write_bytes(new.encode("utf-8"))
        return [real], rel

    result = vault_apply(user, operation, message or f"notes: append to {rel} via site")
    _reindex(user, changed=[rel])
    return result


def edit_note(user, rel, edits, base_sha):
    """Exact-text replacements ``[(old, new), …]`` applied in order, all or nothing. Every ``old``
    must occur exactly once in the text at that moment. ``base_sha`` as in ``save_note``:
    a note changed meanwhile → NoteConflict, nothing written. Returns {"sha": new sha}."""
    rel = _norm(rel)

    def operation(root):
        real, path = note_on_disk(root, rel)
        current = _read(path)
        if current is None:
            raise NoteError("Заметка не найдена.", status=404)
        if sha(current) != base_sha:
            raise NoteConflict(current, sha(current), "")
        text = current
        for number, (old, new) in enumerate(edits, 1):
            count, at = 0, text.find(old)                   # overlapping matches count too («aa» in «aaa» = 2)
            while at >= 0:
                count, at = count + 1, text.find(old, at + 1)
            if count != 1:
                raise NoteError(f"edit {number}: old_text occurs {count} times in the note (must be exactly once); "
                                "nothing was written.")
            text = text.replace(old, new)
        if text == current:
            return [], {"sha": sha(text)}
        path.write_bytes(text.encode("utf-8"))
        return [real], {"sha": sha(text)}

    result = vault_apply(user, operation, f"notes: edit {rel} via site")
    _reindex(user, changed=[rel])
    return result


# --------------------------------------------------------------------------- delete / rename

def delete_note(user, rel, base_sha=None):
    rel = _norm(rel)
    md_path(Path("/tmp/vault-check"), rel)

    def operation(root):
        real, path = note_on_disk(root, rel)
        if not path.exists():
            raise NoteError("Заметка не найдена.", status=404)
        _check_base(path, rel, base_sha)
        path.unlink()
        return [real], rel

    result = vault_apply(user, operation, f"notes: delete {rel} via site")
    _reindex(user, removed=[rel])
    return result


def _link_pattern(targets):
    alternatives = "|".join(re.escape(t) for t in sorted(targets, key=len, reverse=True))
    return re.compile(r"(!?\[\[)(" + alternatives + r")((?:#[^\]|\n]*)?(?:\|[^\]\n]*)?\]\])", re.IGNORECASE)


def _relink(text, old_rel, new_rel, bare_names=True):
    """Rewrite links to the renamed note. Links match case-insensitively like Obsidian; bare
    ``[[Name]]`` links are rewritten only when no other note has that name (VERIFY M5)."""
    old, new = PurePosixPath(old_rel), PurePosixPath(new_rel)
    old_path, new_path = str(old.with_suffix("")), str(new.with_suffix(""))
    by_target = {old_path: new_path, old_path + ".md": new_path + ".md"}
    if bare_names:
        by_target.update({old.stem: new.stem, old.name: new.name})
    lookup = {k.casefold(): v for k, v in by_target.items()}
    pattern = _link_pattern(by_target)
    return pattern.sub(lambda m: m.group(1) + lookup[m.group(2).casefold()] + m.group(3), text)


def _rename_plan(root, rel, new_rel):
    """(source and target as spelled on disk, their paths, {note: text with rewritten links})."""
    asked, wanted = rel, new_rel
    (rel, src), (new_rel, dst) = note_on_disk(root, rel), note_on_disk(root, new_rel)
    if new_rel == rel:                  # only the case / normalisation of the note's own name changes
        new_rel = str(PurePosixPath(rel).with_name(PurePosixPath(wanted).name))
        dst = md_path(root, new_rel)
    if not src.exists():
        raise NoteError("Заметка не найдена.", status=404)
    if dst.exists():                    # also a name that differs from an existing note only by case (disk_rel)
        raise NoteError("Заметка с таким именем уже есть.")
    updates = {}
    files = list(_walk_md(root))
    stem = PurePosixPath(rel).stem.casefold()
    unique = sum(1 for other, _ in files if PurePosixPath(other).stem.casefold() == stem) <= 1
    for other, full in files:
        text = new_text = full.read_bytes().decode("utf-8")          # byte-exact: CRLF notes stay CRLF (VERIFY M4)
        for old in dict.fromkeys((rel, asked)):         # links may spell an NFD-stored name either way
            new_text = _relink(new_text, old, new_rel, bare_names=unique)
        if new_text != text:
            updates[new_rel if other == rel else other] = new_text
    return rel, src, new_rel, dst, updates


def rename_note(user, rel, new_rel, preview=False, base_sha=None):
    """Rename / move with link update in one commit. (A caller with limited rights is checked by
    ``vault_writer.CHANGE_GUARD`` on every note this really changes, relinked ones included.)"""
    rel, new_rel = _norm(rel), unicodedata.normalize("NFC", _norm(new_rel))      # new names are always NFC (R4.5)
    for r in (rel, new_rel):
        md_path(Path("/tmp/vault-check"), r)
    if preview:
        def reader(root):
            *_, target, _dst, updates = _rename_plan(root, rel, new_rel)
            return {"path": target, "affected": sorted(updates)}
        return vault_read(user, reader)

    def operation(root):
        source, src, target, dst, updates = _rename_plan(root, rel, new_rel)
        _check_base(src, rel, base_sha)
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        for other, text in updates.items():
            md_path(root, other).write_bytes(text.encode("utf-8"))
        return sorted({source, target, *updates}), {"path": target, "updated": sorted(updates), "source": source}

    result = vault_apply(user, operation, f"notes: rename {rel} → {new_rel} via site")
    _reindex(user, changed=[result["path"], *[p for p in result["updated"] if p != result["path"]]],
             removed=[result.pop("source")])
    return result


# --------------------------------------------------------------------------- task checkbox (Round 5, F2)

TASK_CHARS = {"todo": " ", "done": "x", "in_progress": "/", "forwarded": ">", "cancelled": "-",
              " ": " ", "x": "x", "/": "/", ">": ">", "-": "-"}
_TASK_LINE = re.compile(r"^(\s*[-*+] )\[(.)\]( .*)$")


def set_task_status(user, rel, raw_line, status, line_no=None):
    """Change ``[c]`` of exactly this task line (matched by its text; ``line_no`` breaks ties).

    The line must still be what the page showed — otherwise NoteConflict-like 409 (reload).
    """
    rel = _norm(rel)
    char = TASK_CHARS.get(status)
    if char is None:
        raise NoteError("Неизвестный статус задачи.")
    if not isinstance(raw_line, str) or not _TASK_LINE.match(raw_line.rstrip("\r")):
        raise NoteError("Это не строка задачи.")
    raw_line = raw_line.rstrip("\r")

    def operation(root):
        path = md_path(root, rel)
        text = _read(path)
        if text is None:
            raise NoteError("Заметка не найдена.", status=404)
        lines = text.split("\n")
        bare = [l.rstrip("\r") for l in lines]
        hits = [i for i, l in enumerate(bare) if l == raw_line]
        if not hits:
            raise NoteError("Задача изменилась в другом месте — обновите заметку.", status=409)
        index = line_no if isinstance(line_no, int) and line_no in hits else hits[0]
        match = _TASK_LINE.match(bare[index])
        if match.group(2) == char:
            return [], {"path": rel, "line": index, "status": status, "changed": False}
        ending = "\r" if lines[index].endswith("\r") else ""
        lines[index] = f"{match.group(1)}[{char}]{match.group(3)}{ending}"
        path.write_bytes("\n".join(lines).encode("utf-8"))
        return [rel], {"path": rel, "line": index, "status": status, "changed": True,
                       "raw": lines[index].rstrip("\r")}

    result = vault_apply(user, operation, f"notes: task status in {rel} via site")
    if result.get("changed"):
        _reindex(user, changed=[rel])
    return result
