"""GitHub Releases firmware client with strict HTTPS allowlist, ETag cache, and SHA-256 verification."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
from typing import Dict, Literal, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
import urllib.request

DEFAULT_GITHUB_REPO = "smilebob/wt9011dcl-gnome"
ALLOWED_HTTPS_HOSTS = frozenset(
    {
        "github.com",
        "api.github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)
USER_AGENT = "wt9011dcl-gnome-esp32-setup/1.1"
RELEASES_META_FILENAME = "releases_meta.json"
SHA256SUMS_FILENAME = "SHA256SUMS.txt"


@dataclass(frozen=True)
class ReleaseInfo:
    """Metadata for a firmware GitHub Release (`firmware-v*`)."""

    tag: str
    assets: Dict[str, str]


class FirmwareDownloadError(RuntimeError):
    """Raised when a firmware release cannot be fetched, redirected safely, or verified."""


class ChecksumMismatchError(FirmwareDownloadError):
    """Raised when a downloaded firmware binary fails SHA-256 verification."""


class _AllowlistedHTTPSRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject any HTTP downgrade or redirect to a host outside ALLOWED_HTTPS_HOSTS."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _validate_https_url(url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in ALLOWED_HTTPS_HOSTS:
        raise FirmwareDownloadError(
            f"URL non autorisée par la liste blanche HTTPS : {url!r}"
        )


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_AllowlistedHTTPSRedirectHandler())


def get_default_cache_dir() -> Path:
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg_cache) if xdg_cache else (Path.home() / ".cache")
    return base / "wt9011dcl-gnome" / "firmware"


def get_github_repo() -> str:
    return os.environ.get("WT9011_FIRMWARE_REPO", DEFAULT_GITHUB_REPO).strip() or DEFAULT_GITHUB_REPO


def artifact_filename(chip: str, mode: Literal["setup", "update"]) -> str:
    """Map canonical chip (`esp32-s3`/`esp32-c3`) and mode (`setup`/`update`) to release filename."""
    if chip not in ("esp32-s3", "esp32-c3"):
        raise ValueError(f"Puce non supportée : {chip!r}")
    if mode == "setup":
        return f"{chip}-merged.bin"
    if mode == "update":
        return f"{chip}-app.bin"
    raise ValueError(f"Mode de téléchargement invalide : {mode!r}")


def _parse_release_payload(payload: list[dict]) -> ReleaseInfo:
    for entry in payload:
        if entry.get("draft") or entry.get("prerelease"):
            continue
        tag = str(entry.get("tag_name", ""))
        if not tag.startswith("firmware-v"):
            continue
        assets = {
            str(asset["name"]): str(asset["browser_download_url"])
            for asset in entry.get("assets", [])
            if asset.get("name") and asset.get("browser_download_url")
        }
        return ReleaseInfo(tag=tag, assets=assets)
    raise FirmwareDownloadError("Aucune release firmware ('firmware-v*') trouvée sur GitHub.")


def _release_to_dict(info: ReleaseInfo) -> dict:
    return {"tag": info.tag, "assets": dict(info.assets)}


def _release_from_dict(data: dict) -> ReleaseInfo:
    return ReleaseInfo(tag=str(data["tag"]), assets=dict(data.get("assets", {})))


def fetch_latest_firmware_release(
    cache_dir: Optional[Path] = None,
    repo: Optional[str] = None,
    timeout_s: float = 15.0,
) -> ReleaseInfo:
    """Fetch latest non-draft `firmware-v*` release using ETag caching in `releases_meta.json`."""
    cache_root = Path(cache_dir) if cache_dir else get_default_cache_dir()
    cache_root.mkdir(parents=True, exist_ok=True)
    meta_path = cache_root / RELEASES_META_FILENAME

    cached_meta: Optional[dict] = None
    if meta_path.is_file():
        try:
            cached_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached_meta = None

    slug = repo or get_github_repo()
    url = f"https://api.github.com/repos/{slug}/releases"
    _validate_https_url(url)

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
    }
    if cached_meta and cached_meta.get("etag"):
        headers["If-None-Match"] = str(cached_meta["etag"])

    req = urllib.request.Request(url, headers=headers)
    opener = _build_opener()
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            body = resp.read().decode("utf-8")
            etag = resp.headers.get("ETag")
            info = _parse_release_payload(json.loads(body))
            meta_payload = {"etag": etag, "release": _release_to_dict(info)}
            meta_path.write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
            return info
    except HTTPError as err:
        if err.code == 304 and cached_meta and "release" in cached_meta:
            return _release_from_dict(cached_meta["release"])
        raise FirmwareDownloadError(f"Erreur GitHub API (HTTP {err.code}) : {err.reason}") from err
    except URLError as err:
        raise FirmwareDownloadError(f"Impossible de contacter GitHub : {err.reason}") from err


def parse_sha256sums(text: str) -> Dict[str, str]:
    """Parse standard `sha256sum` output (`<64-hex>  <filename>`) into `{filename: hex_digest}`."""
    checksums: Dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        digest = parts[0].lower()
        filename = parts[-1].lstrip("*")
        if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
            checksums[filename] = digest
    return checksums


def _download_bytes(url: str, timeout_s: float = 30.0) -> bytes:
    _validate_https_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = _build_opener()
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            return resp.read()
    except (HTTPError, URLError) as err:
        raise FirmwareDownloadError(f"Échec du téléchargement {url} : {err}") from err


def find_cached_firmware(
    chip: str,
    mode: Literal["setup", "update"],
    cache_dir: Optional[Path] = None,
) -> Optional[Path]:
    """Return the most recent cached firmware binary matching `(chip, mode)`, if available."""
    cache_root = Path(cache_dir) if cache_dir else get_default_cache_dir()
    if not cache_root.is_dir():
        return None
    filename = artifact_filename(chip, mode)
    candidates = sorted(
        (d / filename for d in cache_root.iterdir() if d.is_dir() and (d / filename).is_file()),
        key=lambda p: p.parent.name,
        reverse=True,
    )
    return candidates[0] if candidates else None


def download_and_verify(
    chip: str,
    mode: Literal["setup", "update"],
    cache_dir: Optional[Path] = None,
    release: Optional[ReleaseInfo] = None,
    repo: Optional[str] = None,
    timeout_s: float = 30.0,
) -> Path:
    """Download firmware + SHA256SUMS.txt, verify digest, and atomically store in XDG cache.

    Falls back to the local cache if GitHub is unreachable or rate-limited (HTTP 403).
    """
    cache_root = Path(cache_dir) if cache_dir else get_default_cache_dir()
    cache_root.mkdir(parents=True, exist_ok=True)
    filename = artifact_filename(chip, mode)

    try:
        rel = release or fetch_latest_firmware_release(cache_dir=cache_root, repo=repo, timeout_s=timeout_s)
    except FirmwareDownloadError:
        cached = find_cached_firmware(chip, mode, cache_dir=cache_root)
        if cached is not None:
            return cached
        raise

    tag_dir = cache_root / rel.tag
    target_path = tag_dir / filename
    if target_path.is_file():
        return target_path

    if filename not in rel.assets or SHA256SUMS_FILENAME not in rel.assets:
        raise FirmwareDownloadError(
            f"Release {rel.tag} incomplète : '{filename}' ou '{SHA256SUMS_FILENAME}' manquant."
        )

    sums_bytes = _download_bytes(rel.assets[SHA256SUMS_FILENAME], timeout_s=timeout_s)
    checksums = parse_sha256sums(sums_bytes.decode("utf-8"))
    expected_sha = checksums.get(filename)
    if not expected_sha:
        raise FirmwareDownloadError(f"Empreinte SHA-256 absente pour '{filename}' dans {SHA256SUMS_FILENAME}.")

    bin_bytes = _download_bytes(rel.assets[filename], timeout_s=timeout_s)
    actual_sha = hashlib.sha256(bin_bytes).hexdigest().lower()
    if actual_sha != expected_sha:
        raise ChecksumMismatchError(
            f"Échec SHA-256 pour {filename} : attendu {expected_sha}, obtenu {actual_sha}."
        )

    tag_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tag_dir / f".{filename}.tmp.{os.getpid()}"
    try:
        tmp_path.write_bytes(bin_bytes)
        os.replace(tmp_path, target_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    return target_path
