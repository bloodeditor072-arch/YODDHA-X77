from pathlib import Path
from urllib.parse import urlencode

from yoddha.errors import ProviderError
from yoddha.http_client import download_to_file, request_json


def fetch_scene_image(api_key: str, description: str, destination: Path) -> None:
    result = request_json(
        "GET",
        f"https://api.pexels.com/v1/search?{urlencode({'query': description, 'per_page': 1, 'orientation': 'portrait'})}",
        headers={"Authorization": api_key},
    )
    photos = result.get("photos")
    if not isinstance(photos, list) or not photos or not isinstance(photos[0], dict):
        raise ProviderError(f"Pexels returned no image for scene: {description}")
    source = photos[0].get("src")
    url = source.get("portrait") or source.get("large") if isinstance(source, dict) else None
    if not isinstance(url, str):
        raise ProviderError("Pexels response is missing an image URL")
    metadata = download_to_file(url, destination, allowed_hosts={"images.pexels.com"})
    if not metadata["content-type"].startswith("image/"):
        destination.unlink(missing_ok=True)
        raise ProviderError(f"Pexels returned non-image content: {metadata['content-type']}")
    if destination.stat().st_size == 0:
        destination.unlink(missing_ok=True)
        raise ProviderError("Pexels returned an empty image")
