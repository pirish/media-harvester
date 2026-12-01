"""Streaming, size-capped descriptor fetcher & host-boundary validator (Principle I)."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

import defusedxml.ElementTree as DefusedET
import httpx
import structlog

from media_harvester.core.indexers.bencode import parse_torrent_metadata, validate_magnet_uri
from media_harvester.core.indexers.models import DescriptorValidationError
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import (
    IndexerProtocol,
    ReleaseCandidate,
    ReleasePayload,
)

logger = structlog.get_logger(__name__)

DEFAULT_MAX_DESCRIPTOR_BYTES = 10_485_760  # 10 MB
_MAX_REDIRECT_HOPS = 5
_HTML_PREFIX_RE = re.compile(rb"^\s*(?:<!doctype\s+html|<html\b|<head\b|<body\b)", re.IGNORECASE)
_FILENAME_RE = re.compile(r'filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?', re.IGNORECASE)


def _is_html_payload(content_type: str | None, payload: bytes) -> bool:
    if content_type and "text/html" in content_type.lower():
        return True
    return bool(_HTML_PREFIX_RE.match(payload[:256]))


def _extract_filename(content_disposition: str | None, fallback_title: str, ext: str) -> str:
    if content_disposition:
        m = _FILENAME_RE.search(content_disposition)
        if m:
            candidate = m.group(1).strip().strip('"').strip("'")
            if candidate:
                return candidate
    safe_base = re.sub(r"[^A-Za-z0-9._-]+", "_", fallback_title).strip("_") or "release"
    return f"{safe_base[:120]}.{ext}"


def validate_torrent_bytes(
    content: bytes,
    *,
    max_descriptor_bytes: int = DEFAULT_MAX_DESCRIPTOR_BYTES,
    content_type: str | None = None,
) -> tuple[str, str | None, str | None]:
    """Validate .torrent bytes and return (info_hash, info_hash_v2, torrent_name)."""
    if len(content) == 0:
        raise DescriptorValidationError("DESCRIPTOR_EMPTY", "Empty .torrent descriptor payload.")
    if len(content) > max_descriptor_bytes:
        raise DescriptorValidationError(
            "DESCRIPTOR_TOO_LARGE",
            f"Torrent descriptor size ({len(content)} bytes) exceeds limit "
            f"({max_descriptor_bytes} bytes).",
        )
    if _is_html_payload(content_type, content):
        raise DescriptorValidationError(
            "DESCRIPTOR_HTML_RESPONSE",
            "Indexer returned an HTML page (likely a login or error page) instead of a .torrent.",
        )
    summary = parse_torrent_metadata(content)
    return summary.info_hash, summary.info_hash_v2, summary.name


def validate_nzb_bytes(
    content: bytes,
    *,
    max_descriptor_bytes: int = DEFAULT_MAX_DESCRIPTOR_BYTES,
    content_type: str | None = None,
) -> None:
    """Validate .nzb XML bytes safely via defusedxml (blocks XXE/DTD attacks)."""
    if len(content) == 0:
        raise DescriptorValidationError("DESCRIPTOR_EMPTY", "Empty .nzb descriptor payload.")
    if len(content) > max_descriptor_bytes:
        raise DescriptorValidationError(
            "DESCRIPTOR_TOO_LARGE",
            f"NZB descriptor size ({len(content)} bytes) exceeds limit "
            f"({max_descriptor_bytes} bytes).",
        )
    if _is_html_payload(content_type, content):
        raise DescriptorValidationError(
            "DESCRIPTOR_HTML_RESPONSE",
            "Indexer returned an HTML page (likely a login or error page) instead of an .nzb.",
        )
    try:
        root = DefusedET.fromstring(
            content,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except Exception as exc:
        raise DescriptorValidationError(
            "DESCRIPTOR_INVALID_NZB",
            f"Invalid or unsafe NZB XML document: {redact_string(str(exc))}",
        ) from exc

    local_tag = root.tag.split("}", 1)[-1].lower() if isinstance(root.tag, str) else ""
    if local_tag != "nzb":
        raise DescriptorValidationError(
            "DESCRIPTOR_INVALID_NZB",
            f"Expected <nzb> root element, got <{local_tag or 'unknown'}>.",
        )
    has_file = any(
        isinstance(child.tag, str) and child.tag.split("}", 1)[-1].lower() == "file"
        for child in root
    )
    if not has_file:
        raise DescriptorValidationError(
            "DESCRIPTOR_INVALID_NZB",
            "NZB document contains no <file> entries.",
        )


def validate_release_payload(
    payload: ReleasePayload,
    *,
    expected_protocol: IndexerProtocol | None = None,
    max_descriptor_bytes: int = DEFAULT_MAX_DESCRIPTOR_BYTES,
    allow_remote_url: bool = True,
) -> ReleasePayload:
    """Host-boundary validator enforcing Constitution Principle I on any ReleasePayload."""
    if payload.kind == "torrent_bytes":
        if expected_protocol == "usenet":
            raise DescriptorValidationError(
                "DESCRIPTOR_PROTOCOL_MISMATCH",
                "Usenet indexer returned torrent_bytes payload.",
            )
        if payload.content_bytes is None:
            raise DescriptorValidationError(
                "DESCRIPTOR_EMPTY", "torrent_bytes payload is missing content_bytes."
            )
        info_hash, info_hash_v2, _name = validate_torrent_bytes(
            payload.content_bytes,
            max_descriptor_bytes=max_descriptor_bytes,
        )
        return payload.model_copy(
            update={
                "info_hash": info_hash,
                "info_hash_v2": info_hash_v2,
                "size_bytes": len(payload.content_bytes),
            }
        )

    if payload.kind == "nzb_bytes":
        if expected_protocol == "torrent":
            raise DescriptorValidationError(
                "DESCRIPTOR_PROTOCOL_MISMATCH",
                "Torrent indexer returned nzb_bytes payload.",
            )
        if payload.content_bytes is None:
            raise DescriptorValidationError(
                "DESCRIPTOR_EMPTY", "nzb_bytes payload is missing content_bytes."
            )
        validate_nzb_bytes(payload.content_bytes, max_descriptor_bytes=max_descriptor_bytes)
        return payload.model_copy(update={"size_bytes": len(payload.content_bytes)})

    if payload.kind == "magnet_uri":
        if expected_protocol == "usenet":
            raise DescriptorValidationError(
                "DESCRIPTOR_PROTOCOL_MISMATCH",
                "Usenet indexer returned magnet_uri payload.",
            )
        if not payload.magnet_uri:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_MAGNET", "magnet_uri payload is empty."
            )
        uri, magnet_hash, magnet_hash_v2 = validate_magnet_uri(payload.magnet_uri)
        return payload.model_copy(
            update={
                "magnet_uri": uri,
                "info_hash": magnet_hash,
                "info_hash_v2": magnet_hash_v2,
                "size_bytes": len(uri.encode("utf-8")),
            }
        )

    if payload.kind == "remote_url":
        if not allow_remote_url:
            raise DescriptorValidationError(
                "DESCRIPTOR_REMOTE_URL_DISALLOWED",
                "Built-in indexers must fetch and validate descriptors locally.",
            )
        if not payload.remote_url:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_URL", "remote_url payload is empty."
            )
        parsed = urlsplit(payload.remote_url.strip())
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_URL",
                "remote_url must be a valid http:// or https:// URL.",
            )
        return payload.model_copy(
            update={
                "remote_url": payload.remote_url.strip(),
                "size_bytes": 0,
            }
        )

    raise DescriptorValidationError(
        "DESCRIPTOR_INVALID_KIND", f"Unsupported descriptor payload kind: {payload.kind}"
    )


async def fetch_and_validate_descriptor(
    *,
    http_client: httpx.AsyncClient,
    candidate: ReleaseCandidate,
    max_descriptor_bytes: int = DEFAULT_MAX_DESCRIPTOR_BYTES,
    headers: dict[str, str] | None = None,
    cookies: dict[str, str] | None = None,
) -> ReleasePayload:
    """Fetch a candidate's .torrent/.nzb descriptor via bounded streaming or validate magnet URI."""
    # Direct magnet URI (when no .torrent download URL is provided)
    if candidate.protocol == "torrent" and candidate.magnet_uri and not candidate.download_url:
        uri, info_hash, info_hash_v2 = validate_magnet_uri(candidate.magnet_uri)
        return ReleasePayload(
            kind="magnet_uri",
            magnet_uri=uri,
            info_hash=info_hash,
            info_hash_v2=info_hash_v2,
            size_bytes=len(uri.encode("utf-8")),
        )

    target_url = (candidate.download_url or "").strip()
    if not target_url:
        if candidate.protocol == "torrent" and candidate.magnet_uri:
            uri, info_hash, info_hash_v2 = validate_magnet_uri(candidate.magnet_uri)
            return ReleasePayload(
                kind="magnet_uri",
                magnet_uri=uri,
                info_hash=info_hash,
                info_hash_v2=info_hash_v2,
                size_bytes=len(uri.encode("utf-8")),
            )
        raise DescriptorValidationError(
            "DESCRIPTOR_MISSING_URL",
            "Release candidate has neither a download_url nor a magnet_uri.",
        )

    if target_url.lower().startswith("magnet:?"):
        if candidate.protocol == "usenet":
            raise DescriptorValidationError(
                "DESCRIPTOR_PROTOCOL_MISMATCH",
                "Usenet candidate cannot reference a magnet: URI.",
            )
        uri, info_hash, info_hash_v2 = validate_magnet_uri(target_url)
        return ReleasePayload(
            kind="magnet_uri",
            magnet_uri=uri,
            info_hash=info_hash,
            info_hash_v2=info_hash_v2,
            size_bytes=len(uri.encode("utf-8")),
        )

    current_url = target_url
    try:
        for _hop in range(_MAX_REDIRECT_HOPS + 1):
            async with http_client.stream(
                "GET",
                current_url,
                headers=headers,
                cookies=cookies,
                follow_redirects=False,
            ) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("Location", "").strip()
                    if not location:
                        raise DescriptorValidationError(
                            "DESCRIPTOR_INVALID_REDIRECT",
                            "Indexer returned a redirect without a Location header.",
                        )
                    if location.lower().startswith("magnet:?"):
                        if candidate.protocol == "usenet":
                            raise DescriptorValidationError(
                                "DESCRIPTOR_PROTOCOL_MISMATCH",
                                "Usenet descriptor URL redirected to a magnet: URI.",
                            )
                        uri, info_hash, info_hash_v2 = validate_magnet_uri(location)
                        return ReleasePayload(
                            kind="magnet_uri",
                            magnet_uri=uri,
                            info_hash=info_hash,
                            info_hash_v2=info_hash_v2,
                            size_bytes=len(uri.encode("utf-8")),
                        )
                    current_url = urljoin(current_url, location)
                    continue

                if response.status_code >= 400:
                    raise DescriptorValidationError(
                        "DESCRIPTOR_HTTP_ERROR",
                        f"Indexer returned HTTP {response.status_code} while fetching descriptor.",
                    )

                content_length_raw = response.headers.get("Content-Length")
                if content_length_raw is not None:
                    try:
                        declared_size = int(content_length_raw)
                    except ValueError:
                        declared_size = 0
                    if declared_size > max_descriptor_bytes:
                        raise DescriptorValidationError(
                            "DESCRIPTOR_TOO_LARGE",
                            f"Descriptor Content-Length ({declared_size} bytes) exceeds "
                            f"limit ({max_descriptor_bytes} bytes).",
                        )

                content_type = response.headers.get("Content-Type")
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > max_descriptor_bytes:
                        raise DescriptorValidationError(
                            "DESCRIPTOR_TOO_LARGE",
                            f"Descriptor stream exceeded maximum size limit "
                            f"({max_descriptor_bytes} bytes).",
                        )

                raw_bytes = bytes(chunks)
                cd_header = response.headers.get("Content-Disposition")
                if candidate.protocol == "torrent":
                    info_hash, info_hash_v2, _name = validate_torrent_bytes(
                        raw_bytes,
                        max_descriptor_bytes=max_descriptor_bytes,
                        content_type=content_type,
                    )
                    filename = _extract_filename(cd_header, candidate.title, "torrent")
                    return ReleasePayload(
                        kind="torrent_bytes",
                        filename=filename,
                        content_bytes=raw_bytes,
                        info_hash=info_hash,
                        info_hash_v2=info_hash_v2,
                        size_bytes=len(raw_bytes),
                    )

                validate_nzb_bytes(
                    raw_bytes,
                    max_descriptor_bytes=max_descriptor_bytes,
                    content_type=content_type,
                )
                filename = _extract_filename(cd_header, candidate.title, "nzb")
                return ReleasePayload(
                    kind="nzb_bytes",
                    filename=filename,
                    content_bytes=raw_bytes,
                    size_bytes=len(raw_bytes),
                )

        raise DescriptorValidationError(
            "DESCRIPTOR_TOO_MANY_REDIRECTS",
            f"Descriptor fetch exceeded maximum redirect hops ({_MAX_REDIRECT_HOPS}).",
        )
    except DescriptorValidationError as exc:
        logger.warning(
            "indexer_descriptor_rejected",
            indexer_id=candidate.indexer_id,
            protocol=candidate.protocol,
            code=exc.code,
            error=redact_string(str(exc)),
        )
        raise
