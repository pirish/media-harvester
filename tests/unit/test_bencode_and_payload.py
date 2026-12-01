"""Unit tests for bencode v1/v2 info_hash, magnet normalization & strict descriptor validation."""

from __future__ import annotations

import base64

import httpx
import pytest
from tests.fixtures.indexers.samples import (
    load_fixture_bytes,
    make_valid_torrent_hybrid,
    make_valid_torrent_v1,
    make_valid_torrent_v2,
)

from media_harvester.core.indexers.bencode import parse_torrent_metadata, validate_magnet_uri
from media_harvester.core.indexers.models import DescriptorValidationError
from media_harvester.core.indexers.payload import (
    fetch_and_validate_descriptor,
    validate_nzb_bytes,
    validate_release_payload,
    validate_torrent_bytes,
)
from media_harvester.core.plugins.contracts import ReleaseCandidate, ReleasePayload


@pytest.mark.unit
def test_bencode_extracts_v1_v2_and_hybrid_info_hashes() -> None:
    v1_bytes, v1_sha1 = make_valid_torrent_v1()
    meta_v1 = parse_torrent_metadata(v1_bytes)
    assert meta_v1.info_hash == v1_sha1
    assert meta_v1.info_hash_v2 is None
    assert meta_v1.meta_version == 1

    v2_bytes, v2_sha256 = make_valid_torrent_v2()
    meta_v2 = parse_torrent_metadata(v2_bytes)
    assert meta_v2.info_hash_v2 == v2_sha256
    assert meta_v2.info_hash == v2_sha256[:40]
    assert meta_v2.meta_version == 2

    hyb_bytes, hyb_sha1, hyb_sha256 = make_valid_torrent_hybrid()
    meta_hyb = parse_torrent_metadata(hyb_bytes)
    assert meta_hyb.info_hash == hyb_sha1
    assert meta_hyb.info_hash_v2 == hyb_sha256
    assert meta_hyb.meta_version == 2


@pytest.mark.unit
def test_magnet_validation_supports_hex_base32_and_v2_btmh() -> None:
    raw_hash = bytes.fromhex("0123456789abcdef0123456789abcdef01234567")
    b32_hash = base64.b32encode(raw_hash).decode("ascii")

    uri, h1, h2 = validate_magnet_uri(f"magnet:?xt=urn:btih:{b32_hash}&dn=Matrix")
    assert uri.startswith("magnet:?")
    assert h1 == "0123456789abcdef0123456789abcdef01234567"
    assert h2 is None

    v2_hex = "a" * 64
    _, h1_v2, h2_v2 = validate_magnet_uri(f"magnet:?xt=urn:btmh:1220{v2_hex}&dn=Dune")
    assert h2_v2 == v2_hex
    assert h1_v2 == v2_hex[:40]

    with pytest.raises(DescriptorValidationError) as bad:
        validate_magnet_uri("https://example.test/not-a-magnet")
    assert bad.value.code == "DESCRIPTOR_INVALID_MAGNET"


@pytest.mark.unit
def test_rejects_html_login_corrupt_xxe_and_oversized_descriptors() -> None:
    html_bytes = load_fixture_bytes("login_page.html")
    with pytest.raises(DescriptorValidationError) as html_t:
        validate_torrent_bytes(html_bytes, content_type="text/html")
    assert html_t.value.code == "DESCRIPTOR_HTML_RESPONSE"

    with pytest.raises(DescriptorValidationError) as html_n:
        validate_nzb_bytes(html_bytes)
    assert html_n.value.code == "DESCRIPTOR_HTML_RESPONSE"

    with pytest.raises(DescriptorValidationError) as xxe_n:
        validate_nzb_bytes(load_fixture_bytes("xxe_attack.xml"))
    assert xxe_n.value.code == "DESCRIPTOR_INVALID_NZB"

    with pytest.raises(DescriptorValidationError) as corrupt_t:
        validate_torrent_bytes(b"not-valid-bencode-data")
    assert corrupt_t.value.code == "DESCRIPTOR_INVALID_TORRENT"

    v1_bytes, _ = make_valid_torrent_v1()
    with pytest.raises(DescriptorValidationError) as big_t:
        validate_torrent_bytes(v1_bytes, max_descriptor_bytes=10)
    assert big_t.value.code == "DESCRIPTOR_TOO_LARGE"

    # Valid NZB passes
    validate_nzb_bytes(load_fixture_bytes("sample_valid.nzb"))


@pytest.mark.unit
async def test_fetch_and_validate_descriptor_handles_magnet_redirect_and_streaming_cap() -> None:
    v1_bytes, v1_hash = make_valid_torrent_v1()
    nzb_bytes = load_fixture_bytes("sample_valid.nzb")
    html_bytes = load_fixture_bytes("login_page.html")
    magnet_target = f"magnet:?xt=urn:btih:{v1_hash}&dn=Matrix"

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/redirect-to-magnet":
            return httpx.Response(302, headers={"Location": magnet_target})
        if path == "/good.torrent":
            return httpx.Response(
                200,
                content=v1_bytes,
                headers={"Content-Type": "application/x-bittorrent"},
            )
        if path == "/good.nzb":
            return httpx.Response(
                200,
                content=nzb_bytes,
                headers={"Content-Type": "application/x-nzb"},
            )
        if path == "/html-login":
            return httpx.Response(200, content=html_bytes, headers={"Content-Type": "text/html"})
        if path == "/huge.torrent":
            return httpx.Response(200, content=b"d" + (b"x" * 4096) + b"e")
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        # 302 -> magnet: seamless conversion
        cand_redirect = ReleaseCandidate(
            guid="r1",
            title="Matrix",
            protocol="torrent",
            download_url="https://prowlarr.test/redirect-to-magnet",
        )
        res_mag = await fetch_and_validate_descriptor(http_client=client, candidate=cand_redirect)
        assert res_mag.kind == "magnet_uri"
        assert res_mag.info_hash == v1_hash

        # Valid .torrent
        cand_tor = ReleaseCandidate(
            guid="r2",
            title="Matrix",
            protocol="torrent",
            download_url="https://prowlarr.test/good.torrent",
        )
        res_tor = await fetch_and_validate_descriptor(http_client=client, candidate=cand_tor)
        assert res_tor.kind == "torrent_bytes"
        assert res_tor.info_hash == v1_hash

        # Valid .nzb
        cand_nzb = ReleaseCandidate(
            guid="r3",
            title="Matrix",
            protocol="usenet",
            download_url="https://nzb.test/good.nzb",
        )
        res_nzb = await fetch_and_validate_descriptor(http_client=client, candidate=cand_nzb)
        assert res_nzb.kind == "nzb_bytes"
        assert res_nzb.content_bytes == nzb_bytes

        # HTML login page rejected
        cand_html = ReleaseCandidate(
            guid="r4",
            title="Matrix",
            protocol="torrent",
            download_url="https://tracker.test/html-login",
        )
        with pytest.raises(DescriptorValidationError) as exc_html:
            await fetch_and_validate_descriptor(http_client=client, candidate=cand_html)
        assert exc_html.value.code == "DESCRIPTOR_HTML_RESPONSE"

        # Streaming size cap rejected
        cand_huge = ReleaseCandidate(
            guid="r5",
            title="Matrix",
            protocol="torrent",
            download_url="https://tracker.test/huge.torrent",
        )
        with pytest.raises(DescriptorValidationError) as exc_huge:
            await fetch_and_validate_descriptor(
                http_client=client, candidate=cand_huge, max_descriptor_bytes=1024
            )
        assert exc_huge.value.code == "DESCRIPTOR_TOO_LARGE"


@pytest.mark.unit
def test_host_boundary_validate_release_payload_blocks_builtin_remote_url() -> None:
    payload = ReleasePayload(kind="remote_url", remote_url="https://tracker.test/a.torrent")
    validated = validate_release_payload(payload, allow_remote_url=True)
    assert validated.remote_url == "https://tracker.test/a.torrent"

    with pytest.raises(DescriptorValidationError) as disallowed:
        validate_release_payload(payload, allow_remote_url=False)
    assert disallowed.value.code == "DESCRIPTOR_REMOTE_URL_DISALLOWED"
