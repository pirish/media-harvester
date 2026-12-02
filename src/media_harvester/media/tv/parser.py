"""TV Release Parser (`TvMediaParser`) & Scene Numbering Mapping helper (`FR-003`, `FR-005`).

Handles Standard (`S01E05`, `1x05`, `Season 1 Episode 5`), Multi-Episode (`S01E01E02`,
`S01E01-E03`, `S01E01-03`, `1x01-02`), Daily (`YYYY-MM-DD`, `YYYY.MM.DD`), Anime
(`[SubGroup] Title - 042 [1080p][Dual-Audio]`, `042-043`, `102v2`, plus `SxxExx`),
Season Packs (`S02`, `Season 2 Complete`), Complete Series Packs (`S01-S05`, `Complete Series`),
and all 18 TV `mb_per_minute` quality tiers.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from media_harvester.core.config import MediaType
from media_harvester.core.decisions.defaults import STARTER_QUALITY_DEFINITIONS
from media_harvester.core.decisions.models import ParsedReleaseInfo
from media_harvester.core.decisions.parser import normalize_search_text

_VIDEO_EXT_RE = re.compile(r"\.(?:mkv|mp4|m4v|avi|mov|ts|m2ts|webm|wmv)$", re.IGNORECASE)

# Release numbering patterns
_FULL_SERIES_RANGE_RE = re.compile(
    r"(?:^|[\s._\-\[(])S(?P<s1>\d{1,2})\s*[-\u2013]\s*S?(?P<s2>\d{1,2})(?=$|[\s._\-\])])",
    re.IGNORECASE,
)
_FULL_SERIES_WORD_RE = re.compile(
    r"\b(?:complete[\s._-]+series|seasons?[\s._-]+(?P<s1>\d{1,2})\s*(?:-|to|through)\s*(?P<s2>\d{1,2}))\b",
    re.IGNORECASE,
)
_MULTI_SE_REPEAT_RE = re.compile(
    r"(?:^|[\s._\-\[(])S(?P<season>\d{1,2})(?P<eps>(?:E\d{1,3}){2,})(?=$|[\s._\-\])])",
    re.IGNORECASE,
)
_MULTI_SE_RANGE_RE = re.compile(
    r"(?:^|[\s._\-\[(])S(?P<season>\d{1,2})E(?P<ep1>\d{1,3})(?:\s*[-\u2013]\s*E?(?P<ep2>\d{1,3}))+(?=$|[\s._\-\])])",
    re.IGNORECASE,
)
_SINGLE_SE_RE = re.compile(
    r"(?:^|[\s._\-\[(])S(?P<season>\d{1,2})[\s._-]*E(?P<ep>\d{1,3})(?:v\d)?(?=$|[\s._\-\])])",
    re.IGNORECASE,
)
_ALT_X_RE = re.compile(
    r"(?:^|[\s._\-\[(])(?P<season>\d{1,2})x(?P<ep1>\d{1,3})(?:[-\u2013]x?(?P<ep2>\d{1,3}))?(?=$|[\s._\-\])])",
    re.IGNORECASE,
)
_VERBOSE_SE_RE = re.compile(
    r"\bSeason[\s._-]+(?P<season>\d{1,2})[\s._-]+Episode[\s._-]+(?P<ep>\d{1,3})\b",
    re.IGNORECASE,
)
_DAILY_RE = re.compile(
    r"(?:^|[\s._\-\[(])(?P<year>(?:19|20)\d{2})[.\-\s_](?P<month>0?[1-9]|1[0-2])[.\-\s_](?P<day>0?[1-9]|[12]\d|3[01])(?=$|[\s._\-\])])"
)
_SEASON_PACK_SXX_RE = re.compile(
    r"(?:^|[\s._\-\[(])S(?P<season>\d{1,2})(?=$|[\s._\-\])])(?!E\d)",
    re.IGNORECASE,
)
_SEASON_PACK_WORD_RE = re.compile(
    r"\bSeason[\s._-]+(?P<season>\d{1,2})(?:\b|$)",
    re.IGNORECASE,
)
_ANIME_SUBGROUP_RE = re.compile(r"^\[(?P<group>[^\]]{2,32})\]\s*")
_ANIME_DASH_EP_RE = re.compile(
    r"(?:^|\s)[-\u2013]\s*(?P<ep1>\d{1,4})(?:v\d)?(?:\s*[-\u2013~]\s*(?P<ep2>\d{1,4})(?:v\d)?)?(?=\s|$|[\[\(._])"
)
_ANIME_EP_WORD_RE = re.compile(
    r"\b(?:EP|Episode)[\s._-]*(?P<ep1>\d{1,4})(?:[-\u2013](?P<ep2>\d{1,4}))?\b",
    re.IGNORECASE,
)
_ANIME_BATCH_RE = re.compile(
    r"(?:^|[\s._\-\[(])(?P<ep1>\d{2,4})\s*[-\u2013~]\s*(?P<ep2>\d{2,4})(?=$|[\s._\-\])])"
)

# Video / audio / quality / group patterns
_TRAILING_GROUP_RE = re.compile(r"-([A-Za-z0-9]{2,24})$")
_PROPER_RE = re.compile(r"\bPROPER\b", re.IGNORECASE)
_REPACK_RE = re.compile(r"\b(?:REPACK|RERIP)\b", re.IGNORECASE)
_YEAR_RE = re.compile(r"(?:^|[\s._\-\[(])((?:19|20)\d{2})(?=$|[\s._\-\])])")
_DUAL_AUDIO_RE = re.compile(
    r"\b(?:dual[\s._-]*audio|multi[\s._-]*audio|eng[\s._+&-]*jap|jap[\s._+&-]*eng)\b",
    re.IGNORECASE,
)
_MULTI_SUB_RE = re.compile(r"\b(?:multi[\s._-]*subs?|msubs?)\b", re.IGNORECASE)
_UNCENSORED_RE = re.compile(r"\buncensored\b", re.IGNORECASE)
_TEN_BIT_RE = re.compile(r"\b(?:10[\s._-]*bit|hi10p?)\b", re.IGNORECASE)

_LANGUAGE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:japanese|jpn|jap)\b", re.IGNORECASE), "Japanese"),
    (re.compile(r"\b(?:english|eng)\b", re.IGNORECASE), "English"),
    (re.compile(r"\b(?:french|fre|fra|vff|truefrench)\b", re.IGNORECASE), "French"),
    (re.compile(r"\b(?:german|ger|deu)\b", re.IGNORECASE), "German"),
    (re.compile(r"\b(?:spanish|spa|esp|latino)\b", re.IGNORECASE), "Spanish"),
    (re.compile(r"\b(?:italian|ita)\b", re.IGNORECASE), "Italian"),
    (re.compile(r"\b(?:korean|kor)\b", re.IGNORECASE), "Korean"),
    (re.compile(r"\b(?:multi)\b", re.IGNORECASE), "Multi"),
)


@dataclass(frozen=True, slots=True)
class SceneMappingRule:
    scene_title: str | None = None
    scene_season: int | None = None
    target_season: int | None = None
    episode_offset: int = 0
    absolute_offset: int = 0


def _valid_date(year: int, month: int, day: int) -> str | None:
    try:
        d = date(year, month, day)
        if 1950 <= d.year <= 2100:
            return d.isoformat()
    except ValueError:
        return None
    return None


def _detect_tv_quality(
    lower: str,
) -> tuple[str, str | None, str | None, str | None]:
    """Return `(quality_id, source, resolution, modifier)` across all 18 TV quality tiers."""
    res: str | None = None
    if re.search(r"\b(?:2160p|4k|uhd)\b", lower):
        res = "2160p"
    elif re.search(r"\b1080[pi]\b", lower):
        res = "1080p"
    elif re.search(r"\b720p\b", lower):
        res = "720p"
    elif re.search(r"\b(?:480p|576p|360p)\b", lower):
        res = "480p"

    is_remux = bool(re.search(r"\bremux\b", lower))
    is_bluray = bool(re.search(r"\b(?:blu[\s._-]*ray|bdrip|bdremux|brrip|bd)\b", lower))
    is_webdl = bool(
        re.search(
            r"\b(?:web[\s._-]*dl|amzn|nf|netflix|dsnp|atvp|hmax|max|hulu|pcok|cr|crunchyroll|hidive|funi)\b",
            lower,
        )
    )
    is_webrip = bool(re.search(r"\b(?:web[\s._-]*rip)\b", lower))
    # Standalone `.WEB.` token without rip maps to WEBDL (Sonarr convention)
    is_plain_web = (
        bool(re.search(r"(?:^|[\s._\-\[(])web(?:$|[\s._\-\])])", lower)) and not is_webrip
    )
    is_hdtv = bool(re.search(r"\b(?:hdtv|pdtv|dsr|dvb)\b", lower))
    is_dvd = bool(re.search(r"\b(?:dvdrip|dvd|dvdr)\b", lower))
    is_sdtv = bool(re.search(r"\b(?:sdtv|tvrip)\b", lower))

    if is_remux:
        if res == "2160p":
            return ("remux_2160p", "Bluray", "2160p", "remux")
        return ("remux_1080p", "Bluray", "1080p", "remux")

    if is_bluray:
        if res == "2160p":
            return ("bluray_2160p", "Bluray", "2160p", None)
        if res == "720p":
            return ("bluray_720p", "Bluray", "720p", None)
        if res == "480p":
            return ("dvd", "DVD", "480p", None)
        return ("bluray_1080p", "Bluray", "1080p", None)

    if is_webrip:
        if res == "2160p":
            return ("webrip_2160p", "WEBRip", "2160p", None)
        if res == "1080p":
            return ("webrip_1080p", "WEBRip", "1080p", None)
        if res == "720p":
            return ("webrip_720p", "WEBRip", "720p", None)
        if res == "480p":
            return ("webrip_480p", "WEBRip", "480p", None)
        return ("webrip_1080p", "WEBRip", "1080p", None)

    if is_webdl or is_plain_web:
        if res == "2160p":
            return ("webdl_2160p", "WEBDL", "2160p", None)
        if res == "1080p":
            return ("webdl_1080p", "WEBDL", "1080p", None)
        if res == "720p":
            return ("webdl_720p", "WEBDL", "720p", None)
        if res == "480p":
            return ("webdl_480p", "WEBDL", "480p", None)
        return ("webdl_1080p", "WEBDL", "1080p", None)

    if is_hdtv:
        if res == "2160p":
            return ("hdtv_2160p", "HDTV", "2160p", None)
        if res == "1080p":
            return ("hdtv_1080p", "HDTV", "1080p", None)
        if res == "720p":
            return ("hdtv_720p", "HDTV", "720p", None)
        return ("sdtv", "SDTV", "480p", None)

    if is_dvd:
        return ("dvd", "DVD", "480p", None)

    if is_sdtv:
        return ("sdtv", "SDTV", "480p", None)

    # Resolution-only inference (very common for anime `[SubGroup] Show - 01 [1080p]`)
    if res == "2160p":
        return ("webdl_2160p", "WEBDL", "2160p", None)
    if res == "1080p":
        return ("webdl_1080p", "WEBDL", "1080p", None)
    if res == "720p":
        return ("webdl_720p", "WEBDL", "720p", None)
    if res == "480p":
        return ("webdl_480p", "WEBDL", "480p", None)

    return ("sdtv", "SDTV", None, None)


def _detect_video_codec(lower: str) -> str | None:
    if re.search(r"\b(?:av1)\b", lower):
        return "AV1"
    if re.search(r"\b(?:x265|h[\s._-]?265|hevc)\b", lower):
        return "x265"
    if re.search(r"\b(?:x264|h[\s._-]?264|avc)\b", lower):
        return "x264"
    if re.search(r"\b(?:xvid|divx)\b", lower):
        return "XviD"
    return None


def _detect_audio_codec(lower: str) -> str | None:
    if re.search(r"\b(?:truehd|atmos)\b", lower):
        return "TrueHD Atmos" if "atmos" in lower else "TrueHD"
    if re.search(r"\b(?:dts[\s._-]*hd[\s._-]*ma|dts[\s._-]*x)\b", lower):
        return "DTS-HD MA"
    if re.search(r"\b(?:ddp|dd\+|e[\s._-]*ac[\s._-]*3|eac3)\b", lower):
        return "DDP"
    if re.search(r"\b(?:dd5[\s._-]*1|ac3)\b", lower):
        return "AC3"
    if re.search(r"\bflac\b", lower):
        return "FLAC"
    if re.search(r"\bopus\b", lower):
        return "Opus"
    if re.search(r"\baac\b", lower):
        return "AAC"
    if re.search(r"\bdts\b", lower):
        return "DTS"
    return None


def _detect_dynamic_range(lower: str) -> str | None:
    has_dv = bool(re.search(r"\b(?:dv|dovi|dolby[\s._-]*vision)\b", lower))
    has_hdr10plus = bool(re.search(r"\bhdr10(?:\+|plus)\b", lower))
    has_hdr = bool(re.search(r"\bhdr(?:10)?\b", lower))
    has_hlg = bool(re.search(r"\bhlg\b", lower))
    if has_dv and has_hdr10plus:
        return "DV HDR10+"
    if has_dv and has_hdr:
        return "DV HDR10"
    if has_dv:
        return "DV"
    if has_hdr10plus:
        return "HDR10+"
    if has_hdr:
        return "HDR10"
    if has_hlg:
        return "HLG"
    return None


def _clean_series_title(raw_prefix: str) -> str:
    text = re.sub(r"\[[^\]]*\]", " ", raw_prefix)
    text = re.sub(r"\(\s*(?:19|20)\d{2}\s*\)", " ", text)
    text = re.sub(r"[._]+", " ", text)
    text = re.sub(r"\s*[-\u2013]+\s*$", "", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def apply_scene_mappings(
    parsed: ParsedReleaseInfo,
    mappings: Sequence[SceneMappingRule],
) -> tuple[int | None, list[int], list[int]]:
    """Apply optional per-series Scene Numbering Mappings to parsed episode coordinates.

    Returns `(canonical_season, canonical_episodes, canonical_absolute_episodes)`.
    """
    extra = parsed.extra_tokens
    season = extra.get("season_number")
    season_int: int | None = int(season) if isinstance(season, int) else None
    episodes: list[int] = [
        int(x) for x in (extra.get("episode_numbers") or []) if isinstance(x, int)
    ]
    abs_eps: list[int] = [
        int(x) for x in (extra.get("absolute_episode_numbers") or []) if isinstance(x, int)
    ]

    for rule in mappings:
        if rule.scene_season is not None and season_int == rule.scene_season:
            if rule.target_season is not None:
                season_int = rule.target_season
            if rule.episode_offset != 0 and episodes:
                episodes = [max(1, e + rule.episode_offset) for e in episodes]
            if rule.absolute_offset != 0 and abs_eps:
                abs_eps = [max(1, a + rule.absolute_offset) for a in abs_eps]
            break
        if rule.scene_season is None and rule.absolute_offset != 0 and abs_eps:
            abs_eps = [max(1, a + rule.absolute_offset) for a in abs_eps]
            break
        if rule.scene_season is None and rule.episode_offset != 0 and episodes:
            episodes = [max(1, e + rule.episode_offset) for e in episodes]
            break

    return season_int, episodes, abs_eps


class TvMediaParser:
    """Domain-specific TV & Anime Release Parser implementing `MediaParser` (`FR-003`)."""

    media_type: MediaType = "tv"

    def __init__(self) -> None:
        self._quality_titles: dict[str, str] = {
            qd.quality_id: qd.title for qd in STARTER_QUALITY_DEFINITIONS["tv"]
        }

    def parse_release(
        self,
        title: str,
        *,
        categories: Sequence[str] = (),
    ) -> ParsedReleaseInfo:
        cleaned = _VIDEO_EXT_RE.sub("", title.strip())
        lower = cleaned.lower()

        subgroup: str | None = None
        working = cleaned
        sub_m = _ANIME_SUBGROUP_RE.match(working)
        if sub_m:
            subgroup = sub_m.group("group").strip()
            working = working[sub_m.end() :].strip()

        numbering_kind = "unknown"
        season_number: int | None = None
        season_numbers: list[int] = []
        episode_numbers: list[int] = []
        absolute_episode_numbers: list[int] = []
        air_date: str | None = None
        is_season_pack = False
        is_full_series_pack = False
        title_cut_pos = len(working)

        # 1. Full series range (`S01-S05` / `Complete Series`)
        m_full_range = _FULL_SERIES_RANGE_RE.search(working)
        m_full_word = _FULL_SERIES_WORD_RE.search(working)
        if m_full_range:
            s1, s2 = int(m_full_range.group("s1")), int(m_full_range.group("s2"))
            if s2 >= s1:
                numbering_kind = "series_pack"
                is_full_series_pack = True
                is_season_pack = True
                season_numbers = list(range(s1, s2 + 1))
                season_number = s1
                title_cut_pos = min(title_cut_pos, m_full_range.start())
        elif m_full_word:
            numbering_kind = "series_pack"
            is_full_series_pack = True
            is_season_pack = True
            if m_full_word.group("s1") and m_full_word.group("s2"):
                s1, s2 = int(m_full_word.group("s1")), int(m_full_word.group("s2"))
                season_numbers = list(range(s1, s2 + 1)) if s2 >= s1 else [s1]
                season_number = s1
            title_cut_pos = min(title_cut_pos, m_full_word.start())

        # 2. Standard Multi-Episode (`S01E01E02`, `S01E01-E03`, `S01E01-03`)
        if numbering_kind == "unknown":
            m_rep = _MULTI_SE_REPEAT_RE.search(working)
            if m_rep:
                numbering_kind = "standard"
                season_number = int(m_rep.group("season"))
                season_numbers = [season_number]
                episode_numbers = [
                    int(e) for e in re.findall(r"E(\d{1,3})", m_rep.group("eps"), re.IGNORECASE)
                ]
                title_cut_pos = min(title_cut_pos, m_rep.start())
            else:
                m_rng = _MULTI_SE_RANGE_RE.search(working)
                if m_rng:
                    numbering_kind = "standard"
                    season_number = int(m_rng.group("season"))
                    season_numbers = [season_number]
                    raw_span = m_rng.group(0)
                    ep_nums = [
                        int(x)
                        for x in re.findall(
                            r"(?:E|[-\u2013]\s*E?)(\d{1,3})", raw_span, re.IGNORECASE
                        )
                    ]
                    if (
                        len(ep_nums) == 2
                        and ep_nums[1] >= ep_nums[0]
                        and (ep_nums[1] - ep_nums[0]) <= 12
                    ):
                        episode_numbers = list(range(ep_nums[0], ep_nums[1] + 1))
                    else:
                        episode_numbers = sorted(set(ep_nums))
                    title_cut_pos = min(title_cut_pos, m_rng.start())

        # 3. Standard Single Episode (`S01E05`, `1x05`, `1x05-06`, `Season 1 Episode 5`)
        if numbering_kind == "unknown":
            m_se = _SINGLE_SE_RE.search(working)
            if m_se:
                numbering_kind = "standard"
                season_number = int(m_se.group("season"))
                season_numbers = [season_number]
                episode_numbers = [int(m_se.group("ep"))]
                title_cut_pos = min(title_cut_pos, m_se.start())
            else:
                m_x = _ALT_X_RE.search(working)
                if m_x:
                    numbering_kind = "standard"
                    season_number = int(m_x.group("season"))
                    season_numbers = [season_number]
                    e1 = int(m_x.group("ep1"))
                    e2_str = m_x.group("ep2")
                    if e2_str and int(e2_str) >= e1 and (int(e2_str) - e1) <= 12:
                        episode_numbers = list(range(e1, int(e2_str) + 1))
                    else:
                        episode_numbers = [e1]
                    title_cut_pos = min(title_cut_pos, m_x.start())
                else:
                    m_verb = _VERBOSE_SE_RE.search(working)
                    if m_verb:
                        numbering_kind = "standard"
                        season_number = int(m_verb.group("season"))
                        season_numbers = [season_number]
                        episode_numbers = [int(m_verb.group("ep"))]
                        title_cut_pos = min(title_cut_pos, m_verb.start())

        # 4. Daily Air Date (`YYYY-MM-DD`, `YYYY.MM.DD`, `YYYY MM DD`)
        if numbering_kind == "unknown":
            m_daily = _DAILY_RE.search(working)
            if m_daily:
                iso = _valid_date(
                    int(m_daily.group("year")),
                    int(m_daily.group("month")),
                    int(m_daily.group("day")),
                )
                if iso:
                    numbering_kind = "daily"
                    air_date = iso
                    title_cut_pos = min(title_cut_pos, m_daily.start())

        # 5. Season Pack (`S02 1080p`, `Season 02 Complete`)
        if numbering_kind == "unknown":
            m_sp = _SEASON_PACK_SXX_RE.search(working) or _SEASON_PACK_WORD_RE.search(working)
            if m_sp:
                numbering_kind = "season_pack"
                is_season_pack = True
                season_number = int(m_sp.group("season"))
                season_numbers = [season_number]
                title_cut_pos = min(title_cut_pos, m_sp.start())

        # 6. Anime Absolute Numbering (`[SubGroup] Show - 042`, `Show - 042-043`, `EP042`, `01-24`)
        is_anime_cat = any(str(c).startswith("507") for c in categories)
        if numbering_kind == "unknown":
            m_dash = _ANIME_DASH_EP_RE.search(working)
            if m_dash:
                e1 = int(m_dash.group("ep1"))
                e2_str = m_dash.group("ep2")
                if not (1950 <= e1 <= 2035 and e2_str is None and subgroup is None):
                    numbering_kind = "anime"
                    if e2_str and int(e2_str) >= e1 and (int(e2_str) - e1) <= 50:
                        absolute_episode_numbers = list(range(e1, int(e2_str) + 1))
                        if len(absolute_episode_numbers) >= 6:
                            is_season_pack = True
                    else:
                        absolute_episode_numbers = [e1]
                    title_cut_pos = min(title_cut_pos, m_dash.start())
            if numbering_kind == "unknown":
                m_epw = _ANIME_EP_WORD_RE.search(working)
                if m_epw:
                    numbering_kind = "anime"
                    e1 = int(m_epw.group("ep1"))
                    e2_str = m_epw.group("ep2")
                    if e2_str and int(e2_str) >= e1 and (int(e2_str) - e1) <= 50:
                        absolute_episode_numbers = list(range(e1, int(e2_str) + 1))
                    else:
                        absolute_episode_numbers = [e1]
                    title_cut_pos = min(title_cut_pos, m_epw.start())
            if numbering_kind == "unknown" and (subgroup is not None or is_anime_cat):
                m_batch = _ANIME_BATCH_RE.search(working)
                if m_batch:
                    e1, e2 = int(m_batch.group("ep1")), int(m_batch.group("ep2"))
                    if 1 <= e1 < e2 <= 2000 and (e2 - e1) <= 100 and not (1900 <= e1 <= 2100):
                        numbering_kind = "anime"
                        absolute_episode_numbers = list(range(e1, e2 + 1))
                        is_season_pack = len(absolute_episode_numbers) >= 6
                        title_cut_pos = min(title_cut_pos, m_batch.start())

        # Extract quality, video/audio codecs, HDR, edition traits, languages, and release group
        quality_id, source, resolution, modifier = _detect_tv_quality(lower)
        quality_title = self._quality_titles.get(quality_id, quality_id)
        codec = _detect_video_codec(lower)
        audio_codec = _detect_audio_codec(lower)
        dynamic_range = _detect_dynamic_range(lower)
        dual_audio = bool(_DUAL_AUDIO_RE.search(cleaned))
        multi_sub = bool(_MULTI_SUB_RE.search(cleaned))
        is_proper = bool(_PROPER_RE.search(cleaned))
        is_repack = bool(_REPACK_RE.search(cleaned))

        edition_parts: list[str] = []
        if dual_audio:
            edition_parts.append("Dual Audio")
        if dynamic_range:
            edition_parts.append(dynamic_range)
        if _UNCENSORED_RE.search(cleaned):
            edition_parts.append("Uncensored")
        if _TEN_BIT_RE.search(cleaned):
            edition_parts.append("10bit")
        if multi_sub:
            edition_parts.append("Multi-Subs")
        edition = " ".join(edition_parts) if edition_parts else None

        languages = [lang for pat, lang in _LANGUAGE_PATTERNS if pat.search(cleaned)]
        if dual_audio:
            for l_name in ("English", "Japanese"):
                if l_name not in languages:
                    languages.append(l_name)
        if not languages:
            languages = ["English"]

        release_group = subgroup
        if not release_group:
            # Strip trailing bracketed checksum `[ABCD1234]` before checking `-Group`
            no_tail_brackets = re.sub(r"(?:\s*\[[^\]]+\])+$", "", working).strip()
            g_m = _TRAILING_GROUP_RE.search(no_tail_brackets)
            if g_m:
                cand_grp = g_m.group(1)
                if cand_grp.lower() not in {
                    "dl",
                    "rip",
                    "hd",
                    "ma",
                    "audio",
                    "bit",
                    "subs",
                    "x264",
                    "x265",
                }:
                    release_group = cand_grp

        # Extract year if present in title prefix (not daily air date)
        prefix = working[:title_cut_pos].strip()
        year: int | None = None
        if numbering_kind != "daily":
            y_matches = list(_YEAR_RE.finditer(prefix))
            if y_matches:
                yr_val = int(y_matches[-1].group(1))
                if 1950 <= yr_val <= 2035:
                    year = yr_val

        parsed_title = _clean_series_title(prefix) or _clean_series_title(working) or title

        return ParsedReleaseInfo(
            media_type="tv",
            raw_title=title,
            normalized_title=normalize_search_text(parsed_title),
            year=year,
            quality_id=quality_id,
            quality_title=quality_title,
            source=source,
            resolution=resolution,
            codec=codec,
            edition=edition,
            release_group=release_group,
            language=languages[0] if languages else "English",
            is_proper=is_proper,
            is_repack=is_repack,
            quality_modifier=modifier,
            extra_tokens={
                "parsed_title": parsed_title,
                "languages": languages,
                "numbering_kind": numbering_kind,
                "season_number": season_number,
                "season_numbers": season_numbers,
                "episode_numbers": episode_numbers,
                "absolute_episode_numbers": absolute_episode_numbers,
                "air_date": air_date,
                "is_season_pack": is_season_pack,
                "is_full_series_pack": is_full_series_pack,
                "subgroup": subgroup,
                "dual_audio": dual_audio,
                "dynamic_range": dynamic_range,
                "audio_codec": audio_codec,
            },
        )

    def matches_target(
        self,
        parsed: ParsedReleaseInfo,
        *,
        expected_title: str | None = None,
        expected_year: int | None = None,
        expected_external_ids: Mapping[str, str] | None = None,
    ) -> tuple[bool, str | None]:
        _ = expected_external_ids
        if not expected_title:
            return True, None
        exp_norm = normalize_search_text(expected_title)
        cand_norm = parsed.normalized_title
        if not exp_norm or not cand_norm:
            return True, None

        exp_tokens = set(exp_norm.split())
        cand_tokens = set(cand_norm.split())
        if exp_norm in cand_norm or cand_norm in exp_norm:
            title_ok = True
        else:
            overlap = len(exp_tokens & cand_tokens)
            title_ok = overlap >= max(1, int(len(exp_tokens) * 0.7))

        if not title_ok:
            shown_title = str(parsed.extra_tokens.get("parsed_title") or parsed.normalized_title)
            return (
                False,
                f"Series title mismatch: expected '{expected_title}', parsed '{shown_title}'",
            )
        if expected_year and parsed.year and abs(expected_year - parsed.year) > 1:
            return False, f"Series year mismatch: expected {expected_year}, parsed {parsed.year}"
        return True, None
