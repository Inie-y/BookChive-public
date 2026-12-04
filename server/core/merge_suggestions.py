"""Consolidation-candidate grouping for /api/series/suggestions.

Extracted from api/series.py::series_suggestions() ([Cleaning] TODO — that
route did cache-check + fuzzy-suggestion lookup + this grouping + metadata
enrichment all in one ~100-line function). Pure function, no Flask
request/response handling, so it's testable without a test client.

GROUPING PRIORITY (what decides that two files are one work; user 2026-10-21: "the title is identical, so go by that --
the series text id can stay as a field"). Higher wins; each rule only ever ADDS files to a group, never splits a decided one:
  0. Gate (suggestion_signal): a file takes part only with a platform series_id OR a title that marks an episode / part;
     no_merge.flag files and unknown-author files (they may only JOIN a group, see _attach_unknown_author_books) are out.
  1. SAME AUTHOR + SAME TITLE ROOT = one work, whatever series ids the files carry (_unify_same_title_groups). An id-less
     file of that title joins it (_absorb_idless_groups).
  2. A platform series_id groups files whose titles differ (a side story, unrelated episode titles) -- the id is stored on
     the file and still counts, it just no longer decides over an identical title.
     A subtitle "<other title> 外 / 외전 / 번외" joins the two works of the same author (core.side_story_link).
     The same title with order-mark subtitles ("하나" / "둘") opens a group (core.ordinal_subtitle).
  3. Version siblings (_merge_version_siblings) and cross-author anthologies (title-keyword) keep their own rules.
  4. Guards: a series_id group of more than 8 files with several title roots is a CONTAINER and is re-clustered by root
     (_split_oversized_series_id_group); unregistered clusters unrelated to the registered part leave as their own
     suggestion (_split_unrelated_new_clusters).
  5. Kind: all files registered -> no suggestion; some registered -> "add-to-series"; none -> "consolidate".
The order of the stages in build_consolidate_suggestions() is this list; tests/test_same_title_group_unify.py pins 1 and 2.
"""
from __future__ import annotations

import functools
import re
from collections import defaultdict
from pathlib import Path
from typing import Callable

from core.merge_policy import is_no_merge, no_merge_ids  # noqa: F401 -- is_no_merge stays importable from here
from core.ordinal_subtitle import open_ordinal_subtitle_groups
from core.schema import is_unknown_author
from core.side_story_link import link_subtitle_side_stories


def _bid(book: dict) -> str:
    """A book row's stable id -- 'id' then 'file_id', stripped."""
    return str(book.get('id') or book.get('file_id') or '').strip()


def _btitle(book: dict) -> str:
    """A book row's display title, falling back to its id."""
    return str(book.get('title') or _bid(book) or '')


def _group_fully_registered(
    member_ids: list[str], registered_series_of: Callable[[str], str | None],
) -> bool:
    """True when every member maps to the SAME series_registry entry (the
    group is already merged/registered -- drop it). A partial match or a
    split across two series is False, so a half-done grouping still shows.
    """
    registered = {registered_series_of(mid) for mid in member_ids if mid}
    return len(registered) == 1 and None not in registered


@functools.lru_cache(maxsize=50000)
def _stripped_title(title: str) -> str:
    """The title without episode words (number, 上/中/下, 권, 화, 편, 외전 ...) -- "" when nothing is left."""
    from core.normalize import normalize_series_title

    return normalize_series_title(str(title or "")).strip()


# Digits glued to a Hangul character ("봄4겨울2") are part of a name: episode words are set apart by a space, a
# dash or brackets. normalize_series_title() still strips a glued trailing number ("기다린다14" -> "기다린다") because
# the grouping keys rely on that, so for the DISPLAY title those digits are swapped for private-use stand-ins
# that no episode regex matches, then swapped back.
_GLUED_DIGITS_RE = re.compile(r"(?<=[가-힣])\d+")
_PROTECT = {ord(d): chr(0xE000 + int(d)) for d in "0123456789"}
_UNPROTECT = {chr(0xE000 + n): str(n) for n in range(10)}


def _display_stripped(title: str) -> str:
    """Like _stripped_title(), but a number glued to a Hangul character is kept."""
    protected = _GLUED_DIGITS_RE.sub(lambda m: m.group(0).translate(_PROTECT), str(title or ""))
    stripped = _stripped_title(protected)
    return "".join(_UNPROTECT.get(ch, ch) for ch in stripped)


def _same_root(a: str, b: str) -> bool:
    key = lambda t: "".join(str(t).casefold().split())  # noqa: E731
    return key(a) == key(b)


def _group_display_title(ordered_books: list[dict], sid: str) -> str:
    """The suggested series title: the FIRST member's series_title / series_name (else its own title)
    with the episode words stripped (number, 편/화/부/권, A/B/C, 외전, 상중하/上中下 ...) -- user rule
    2026-10-14. Other members are not consulted: the user can edit the title in the Merge tab before
    accepting. If stripping leaves nothing, the unstripped text is shown; the last fallback is sid.

    Manual imports set series_name = the file's own title ("고래의 항로 下"), so a platform/explicit
    name is stripped too; a name without episode words ("정식 시리즈명") comes through unchanged.
    """
    from core.normalize import _strip_arc_and_chapter_noise

    first = ordered_books[0]
    base = (
        str(first.get('series_title') or '').strip()
        or str(first.get('series_name') or '').strip()
        or str(first.get('title') or '').strip()
    )
    # The same arc / chapter pass the group KEY uses ("창가자리 - 자각 (1) - 10 - 소설" -> "창가자리"), so the suggested
    # title is the root the members were grouped under, not the first member's whole dashed title.
    return _display_stripped(_strip_arc_and_chapter_noise(base)) or base or sid


def _is_bare_title(title: str) -> bool:
    """A title with no episode words at all (nothing stripped): "가까운 길, 먼 길"."""
    t = str(title or "").strip()
    return bool(t) and _same_root(_stripped_title(t), t)


def _prologue_first(ordered_books: list[dict]) -> list[dict]:
    """A numberless, bare title is the PROLOGUE when its siblings are numbered / lettered parts
    (user rule 2026-10-14): move it before episode 1. Nothing moves when no sibling is numbered, or
    when the title carries a label ("X: 예열") or completion mark ("X 完") -- those are not bare."""
    from core.normalize import extract_episode_no
    from core.series_order import order_title

    def _ep(b: dict) -> int | float:
        return extract_episode_no(order_title(_btitle(b), b.get('subtitle')))

    numbered = any(_ep(b) < 800000 or not _is_bare_title(_btitle(b)) for b in ordered_books)
    if not numbered:
        return ordered_books
    prologue = [b for b in ordered_books if _is_bare_title(_btitle(b)) and _ep(b) == 999999]
    return prologue + [b for b in ordered_books if b not in prologue]


def _member_sort_key(title: str, date: str, subtitle: str = '') -> tuple:
    """Natural reading order for one merge-suggestion member.

    Episode number first (1,2,...,10,11) via
    core.normalize.extract_episode_no() -- the ONE shared "reading order"
    key: build_consolidation_plan() sorts its merged chapter list by it,
    and scripts/recover_dropped_merge_content.py orders recovered chapters
    by it, so every "list a series' parts" path agrees (Anti-Spaghetti
    Rule 3). It ranks plain episodes by their number, side stories
    (외전/번외 -> 900000+, ordered among themselves), volume markers
    (N부 -> 800000+), and a completion marker (完 -> 1999998) below the
    numbered chapters; a genuinely numberless / different title lands at
    999999 (normal) or 1999999 (special) -- last. Publish date ascending
    then title casefold are the tiebreaks within one rank.
    """
    from core.normalize import extract_episode_no
    from core.series_order import order_title

    from core.published_at import normalize_published_at

    t = order_title(title, subtitle)
    # last rule: the day the original post was uploaded, oldest first; a missing date goes last
    return (extract_episode_no(t), normalize_published_at(date) or "￿", t.casefold())


def suggestion_signal(book: dict) -> str:
    """Why this book may belong to a series at all, or "" when it carries no signal (then it is never suggested).

    Per platform (user ask 2026-10-15: DC episodes titled "... 84화" never showed up because DC's own
    series block is optional and the old gate only accepted 上/下, A/B/C or a bare trailing number):
    - a platform series_id ("platform-series"): Postype series, Joara book code, DCInside [시리즈] block.
      Trusted on its own; Joara chapters always have one.
    - no series_id (Postype posts outside a series, DCInside posts without a [시리즈] block, manual uploads):
      the TITLE must say it is an episode -- part marker (上/中/下, A/B/C), a bare trailing number, or an
      explicit episode word (N화, N~M화, N편, 제N장, ep.N, "15 <최종화>", 完 ...) -> "title-marker".
    A same-titled orphan with none of these stays out (a "1984" is not episode 1984).
    """
    from core.normalize import get_part_marker, has_explicit_episode_marker, has_numeric_episode_suffix

    if str(book.get('series_id') or '').strip():
        return 'platform-series'
    title = str(book.get('title') or _bid(book))
    if get_part_marker(title) or has_numeric_episode_suffix(title) or has_explicit_episode_marker(title):
        return 'title-marker'
    return ''


def _group_books_by_key(books: list[dict], library_dir: Path) -> dict:
    """Stage 1: bucket books by scripts.consolidate_series._group_key_for()
    (author, series_key), skipping any with no/unknown author or a
    no_merge.flag. Returns {(author, series_key): [book, ...]}.

    A book with NO platform series_id is normally skipped too -- title-only
    matching was deliberately removed as the old fuzzy-title suggestion kind
    (too noisy: see devlogs/DEVLOG-2026-09.md, 2026-09-06). Two exceptions
    allow series_id-less books to group:

    The gate itself is suggestion_signal() (per-platform rules, 2026-10-15). The two cases below are
    what it accepts for a series_id-less book:

    1. Title carries an explicit order marker (added 2026-09-17):
       core.normalize.get_part_marker()'s 상/중/하/上/中/下 or a bare
       trailing letter (A/B/C/D...). Real case: an author splits a work
       into "제목 上"/"제목 下" and NEITHER half ever gets a platform
       series_id, so they'd otherwise never be suggested at all.

    2. Title ends with a numeric episode suffix like "...1"/"...2"/"...3"
       (added 2026-09-22): core.normalize.has_numeric_episode_suffix().
       Real case: Postype series_id=None for "등대의 하루는 미치거나 돌았거나
       아프거나 1"/"2"/"3" etc. Users can filter unwanted suggestions in UI.

    In both cases, grouping is on EXACT stripped-title match via
    _group_key_for()'s title-root fallback (not a similarity score), so an
    arbitrary same-titled series_id-less orphan with no marker/suffix still
    stays excluded (see test_book_without_series_id_and_without_order_marker_still_excluded).
    """
    from scripts.consolidate_series import _group_key_for

    sid_groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    unknown_author: list[dict] = []
    bare: list[dict] = []
    flagged = no_merge_ids(library_dir, (_bid(book) for book in books))      # one parallel pass, not one stat per book
    for book in books:
        sid = str(book.get('series_id') or '').strip()
        author = str(book.get('author') or '').strip()
        file_id = _bid(book)
        title = str(book.get('title') or file_id)
        # A book needs a platform series_id or a title that marks it as an episode (see suggestion_signal).
        if file_id and file_id in flagged:
            continue
        if not suggestion_signal(book):
            if not is_unknown_author(author):
                bare.append(book)                # never grouped on its own; may JOIN a group of its own title root below
            continue
        if is_unknown_author(author):
            unknown_author.append(book)          # never grouped on its own; may JOIN a known author's group below
            continue
        sid_groups[_group_key_for(title, author, sid)].append(book)
    _open_twin_groups(sid_groups, _attach_bare_title_books(sid_groups, bare))
    _attach_unknown_author_books(sid_groups, unknown_author)
    link_subtitle_side_stories(sid_groups, bare)
    open_ordinal_subtitle_groups(sid_groups, bare)
    return sid_groups


def _attach_bare_title_books(sid_groups: dict, bare: list[dict]) -> list[dict]:
    """A file with no series id and no episode mark ("두 번째 봄") joins the group of the SAME author and the same
    title root ("두 번째 봄 외전 : Spring Again"): the main work next to its side story. It never opens a group by
    itself -- two identical bare titles stay out, a "1984" is not episode 1984 -- and it joins only a group that
    already exists, so a bare title is attached to a work the author really continued under that name (user 2026-10-21).
    Returns the bare books that joined nothing (see _open_twin_groups)."""
    if not bare:
        return []
    from scripts.consolidate_series import _group_key_for, _series_key_for_group

    keys_by_root: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for key, members in sid_groups.items():
        author, _series_key = key
        for root in {_series_key_for_group(_btitle(member)) for member in members}:
            keys_by_root[(author, root)].append(key)
    unattached: list[dict] = []
    for book in bare:
        author = str(book.get('author') or '').strip()
        key = _group_key_for(_btitle(book), author, '')
        targets = keys_by_root.get((key[0], key[1]))
        if targets:
            sid_groups[min(targets)].append(book)
        else:
            unattached.append(book)
    return unattached


_TWIN_MIN_ROOT = 3          # letters / digits a title needs to be compared at all ("꿈" and "꿈!" prove nothing)


def _letters(text: str) -> str:
    """The title's letters and digits only (NFKC, lower case, a leading [tag] dropped): "…이유 +)" and "…이유" share it."""
    import re
    import unicodedata
    text = unicodedata.normalize('NFKC', text or '').lower()
    text = re.sub(r'^(?:\s*\[[^\]]*\]\s*)+', '', text)
    return re.sub(r'[\W_]+', '', text)


def _written(text: str) -> str:
    """The title as written for the question "is this the same text?": spacing and case ignored, punctuation kept."""
    import re
    import unicodedata
    text = unicodedata.normalize('NFKC', text or '').lower()
    return re.sub(r'\s+', '', re.sub(r'^(?:\s*\[[^\]]*\]\s*)+', '', text))


def _open_twin_groups(sid_groups: dict, bare: list[dict]) -> None:
    """A main work and its extra written under the same title with an ending mark: "세가지 질문 혹은 세가지 대답" and
    "세가지 질문 혹은 세가지 대답 +)", "A" / "A!" / "A!!", same known author, no series id, no episode number. Neither would ever
    open a group (no signal), and the mark even leaked into the group key. They share the same letters and digits but are WRITTEN
    differently, which is what separates them from a duplicate (the very same title twice: the Dupes tab) and from a "1984" orphan.
    A group opens only with two or more written titles; it is still only a proposal the user confirms (user 2026-10-21)."""
    twins: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for book in bare:
        root = _letters(_btitle(book))
        if len(root) >= _TWIN_MIN_ROOT:
            twins[(str(book.get('author') or '').strip(), root)].append(book)
    for (author, root), members in twins.items():
        if len({_written(_btitle(m)) for m in members}) >= 2:
            sid_groups[(author, f'twin:{root}')].extend(members)


def _attach_unknown_author_books(sid_groups: dict, orphans: list[dict]) -> None:
    """A work with no known author (a manual upload, a page without a byline) may still be the side story of a known
    author's series: "[예시] 도서부장X방송부장 번외" next to the Postype "도서부장X방송부장". It joins a group when its
    title root equals a member's title root AND exactly one known-author group has that root -- two authors with the
    same root is ambiguous, and a wrong series is worse than a missing one, so it then stays out. The user still
    confirms the suggestion (it is only ever a proposal)."""
    from scripts.consolidate_series import _series_key_for_group

    roots: dict[str, set] = defaultdict(set)
    for group_key, members in sid_groups.items():
        for member in members:
            root = _series_key_for_group(_btitle(member))
            if root:
                roots[root].add(group_key)
    for book in orphans:
        keys = roots.get(_series_key_for_group(_btitle(book)), set())
        if len(keys) == 1:
            sid_groups[next(iter(keys))].append(book)


def _split_unrelated_new_clusters(
    author: str, series_key: str, members: list[dict], registered_series_of: Callable[[str], str | None],
) -> dict[tuple[str, str], list[dict]]:
    """A platform series that is really a COLLECTION: part of it is registered as one series, and the unregistered
    rest holds a different work. "가명여섯"'s Postype series 100020 held the 원작판타지 AU series (registered) next to
    "도서부장X방송부장" + its side story, and the suggestion offered to ADD those two to the Harry Potter series.

    The unregistered members whose title root matches no registered member, in clusters of 2 or more with the same
    root, leave as their own group (their own suggestion). Unregistered members that match a registered root, and a
    lone unrelated one (the episodes of a real series often carry unrelated titles), stay where they were."""
    from scripts.consolidate_series import _series_key_for_group

    registered = [m for m in members if registered_series_of(_bid(m))]
    fresh = [m for m in members if not registered_series_of(_bid(m))]
    if not registered or len(fresh) < 2:
        return {(author, series_key): members}
    registered_roots = {_series_key_for_group(_btitle(m)) for m in registered}
    by_root: dict[str, list[dict]] = defaultdict(list)
    for member in fresh:
        by_root[_series_key_for_group(_btitle(member))].append(member)
    stay = list(registered)
    leaving: dict[tuple[str, str], list[dict]] = {}
    for root, cluster in by_root.items():
        if not root or root in registered_roots or len(cluster) < 2:
            stay.extend(cluster)
        else:
            leaving[(author, f"{series_key}#root:{root}")] = cluster
    if not leaving:
        return {(author, series_key): members}
    return {(author, series_key): stay, **leaving}


def hidden_by_ignore(group_key: str, member_ids, ignored: set, ignored_members: dict | None) -> bool:
    """Is this group hidden by the user's Ignore? Only while it holds nothing the user has not seen: the file_ids
    the group had when it was ignored are remembered, and a group that gained a file since (a new chapter, a side
    story) is suggested again. An ignore recorded before that snapshot existed hides the group as it always did."""
    if group_key not in ignored:
        return False
    seen = (ignored_members or {}).get(group_key)
    return seen is None or set(member_ids) <= seen


def _suggestion_from_group(
    group_author: str,
    series_key: str,
    group_books: list[dict],
    ignored: set,
    registered_series_of: Callable[[str], str | None],
    reason_fn: Callable[[str, str], str],
    ignored_members: dict | None = None,
) -> dict | None:
    """Stage 3: turn one (already oversized-split) group into a suggestion dict.

    Kinds:
    - None: skip (too few, fully registered, or ignored). A fully registered
      group needs no decision, and the Series Registry list already shows it,
      so it is not reported at all (user decision 2026-09-25; the short-lived
      "already-registered" kind is gone).
    - "consolidate": fresh files, not yet registered
    - "add-to-series": some files already registered to same series, others new
    """
    from scripts.consolidate_series import _plan_item_id

    if len(group_books) < 2:
        return None

    book_ids = [_bid(b) for b in group_books]
    registered_ids = {bid: registered_series_of(bid) for bid in book_ids}

    if _group_fully_registered(book_ids, registered_series_of):
        return None

    # Check if partially registered (some files already in registry, others new)
    registered_sids = {sid for sid in registered_ids.values() if sid}
    is_partially_registered = (
        len(registered_sids) == 1 and  # All registered ones point to same series_id
        len(registered_ids) > len(registered_sids)  # But not all files are registered
    )

    if is_partially_registered:
        group_key = f"add:{_plan_item_id(group_author, series_key)}"
        suggestion_kind = 'add-to-series'
    else:
        group_key = f"consolidate:{_plan_item_id(group_author, series_key)}"
        suggestion_kind = 'consolidate'

    if hidden_by_ignore(group_key, book_ids, ignored, ignored_members):
        return None

    # Natural reading order (ep 1,2,...,10,11)
    group_books = _prologue_first(sorted(
        group_books,
        key=lambda b: _member_sort_key(_btitle(b), b.get('publishedAt') or b.get('published_at') or b.get('date') or '', b.get('subtitle') or ''),
    ))

    is_anthology = group_author == '__anthology__'
    sid = series_key.removeprefix('series_id:') if series_key.startswith('series_id:') else ''

    # For add-to-series, distinguish existing vs new files
    new_book_ids = [bid for bid in book_ids if registered_ids[bid] is None]
    existing_book_ids = [bid for bid in book_ids if registered_ids[bid] is not None]

    result = {
        'group_key': group_key,
        'series_title': _group_display_title(group_books, sid),
        'author': str(group_books[0].get('author') or '').strip() if is_anthology else group_author,
        'book_ids': [_bid(b) for b in group_books],
        'titles': [_btitle(b) for b in group_books],
        'kind': suggestion_kind,
        'series_key': series_key,
        'reason': ('Same title, different ending marks' if series_key.startswith('twin:')
                   else 'Subtitle names it as a side story' if series_key.startswith('side:')
                   else 'Same title, numbered subtitles' if series_key.startswith('ordinal:')
                   else reason_fn(sid, 'anthology' if is_anthology else 'series_id')),
    }

    # Add file lists for add-to-series
    if suggestion_kind == 'add-to-series':
        result['new_book_ids'] = new_book_ids
        result['existing_book_ids'] = existing_book_ids

    return result


def build_consolidate_suggestions(
    books: list[dict],
    ignored: set,
    library_dir: Path,
    reason_fn: Callable[[str, str], str],
    registry_of: Callable[[str], str | None] | None = None,
    ignored_members: dict | None = None,
) -> list[dict]:
    """Group library entries sharing the same platform series_id + author
    into consolidate-kind merge suggestions (separate library entries that
    can be merged into one file).

    registry_of(file_id) -> series_id | None: looks up whether a file is
    already registered in a core.series_registry series. A group whose
    members ALL map to the same series_id is dropped -- it has already been
    merged (registered). Since the physical-merge logic was retired (commit
    61bbfa2), the 통합 button's apply path (consolidate_by_ids()) only writes
    a series_registry record and changes nothing else this function keys off
    (the books keep their platform series_id), so without this check the same
    group is re-derived on every scan and 통합 looks like a no-op. Defaults to
    core.series_registry.file_series_index() when not injected (tests pass a
    stub).

    Grouping key computation is delegated to
    scripts.consolidate_series._group_key_for() — the same function the
    CLI/Admin dry-run path (_group_entries_from_index()) uses — instead of a
    narrower (author, sid) rule, so this respects no_merge.flag and groups
    anthology-titled entries across different authors the same way the CLI
    path does. Some Postype series_id values are also platform-side
    placeholders shared across many unrelated authors' posts, which is why
    _group_key_for() still requires matching author outside the anthology
    case. Oversized series_id groups (a shared fandom/collection container
    rather than a per-work id — see devlogs/TODO.md, 먼 나라의 지도/SAMPLEWORK
    bug) are then re-split by title root via the same
    _split_oversized_series_id_group() helper the CLI path uses, so both
    stay on one shared policy (Anti-Spaghetti Rule 3).

    reason_fn(sid, match_kind) — match_kind is 'anthology' when the title
    matched the cross-author anthology-keyword case, otherwise 'series_id'
    (every group reaching this function has a real platform series_id; a
    book with no series_id at all is filtered out below before grouping).
    """
    from scripts.consolidate_series import _split_oversized_series_id_group
    suggestions: list[dict] = []

    if registry_of is None:
        from core.series_registry import file_series_index
        _file_to_series = file_series_index()
        registered_series_of = lambda fid: _file_to_series.get(fid) or None  # noqa: E731
    else:
        registered_series_of = registry_of

    # Stage 1: Group books by series_id + author, then let series_id-less episodes of the same
    # work join its platform-series group (one suggestion per work, not two)
    from scripts.consolidate_series import _absorb_idless_groups, _merge_version_siblings, _unify_same_title_groups
    title_of = lambda b: str(b.get('title') or _bid(b))  # noqa: E731
    sid_groups = _absorb_idless_groups(
        _unify_same_title_groups(_merge_version_siblings(_group_books_by_key(books, library_dir), title_of), title_of),
        title_of,
    )

    # Stage 2: Split oversized groups
    split_groups: dict[tuple[str, str], list[dict]] = {}
    for (group_author, series_key), group_books in sid_groups.items():
        title_of = lambda b: str(b.get('title') or b.get('id') or b.get('file_id') or '')  # noqa: E731
        split_groups.update(_split_oversized_series_id_group(group_author, series_key, group_books, title_of))

    # Stage 2b: a collection series: its unregistered, unrelated cluster is a suggestion of its own
    for (group_author, series_key), group_books in list(split_groups.items()):
        split_groups.update(_split_unrelated_new_clusters(group_author, series_key, group_books, registered_series_of))

    # Stage 3: Generate consolidate/add-to-series suggestions
    for (group_author, series_key), group_books in sorted(split_groups.items()):
        s = _suggestion_from_group(
            group_author, series_key, group_books, ignored, registered_series_of, reason_fn, ignored_members,
        )
        if s is not None:
            suggestions.append(s)

    return suggestions

# build_consolidated_review_suggestions() (the "verify-consolidated" suggestion
# kind for legacy consolidated.flag groups) was removed 2026-09-06 -- it re-ran
# a per-group plan over every consolidated.flag dir on each uncached
# /api/series/suggestions call. Those legacy entries were all un-merged since
# and the migration script is deleted. See devlogs/DEVLOG-2026-09.md, 2026-09-06.
