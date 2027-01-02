import json
import math
import os
import random
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from yoddha.config import Settings
from yoddha.errors import PipelineError
from yoddha.render import media_duration, render_video, validate_video
from yoddha.shot_planner import plan_motion_scenes
from yoddha.state import StateStore
from yoddha.text import story_fingerprint
from yoddha.trending import fetch_trending_topics
from yoddha.trend_filter import filter_story_topics
from yoddha.trend_story import generate_trend_story
from yoddha.story import generate_story as generate_ai_story, generate_motion_scenes
from yoddha.image_provider import ImageProvider, KaggleBundleProvider, identity_prompt, scene_prompt
from yoddha.video_provider import ReplicateVideoProvider, ShutterVideoProvider
from yoddha.kaggle_video import KaggleWanVideoProvider, require_kaggle_credentials
from yoddha.local_story import generate_story as generate_local_story
from yoddha.edge_voice import synthesize_voice as edge_voice
from yoddha.youtube import (
    build_youtube_service, content_hash, upload_thumbnail as upload_youtube_thumbnail,
    upload_video as upload_youtube, verify_youtube_access,
)


DRY_RUN_STORY = {
    "id": "dry-run-preview",
    "created_at": "dry-run",
    "category": "नैतिक कथा",
    "title": "दया र सहयोग",
    "narration": "यो परीक्षण कथा हो। सहयोग र दयाले हाम्रो समाजलाई बलियो बनाउँछ।",
    "scenes": [{"description": "पहाडको गाउँ"}, {"description": "सहयोग"}],
}


def _run_media(command):
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except (FileNotFoundError, subprocess.CalledProcessError) as error:
        raise PipelineError(f"FFmpeg media generation failed: {error}") from error


def _create_dry_run_assets(settings):
    directory = settings.output_directory / "dry-run"
    directory.mkdir(parents=True, exist_ok=True)
    images = []
    for index, color in enumerate(("0x356859", "0x947d52"), 1):
        image = directory / f"scene-{index}.png"
        _run_media([
            settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s=540x960:d=1",
            "-frames:v", "1", str(image)
        ])
        images.append(image)
    voice = directory / "synthetic-voice.wav"
    _run_media([
        settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
        "-c:a", "pcm_s16le", str(voice)
    ])
    return directory, images, voice


def _create_scene_image(description, destination, ffmpeg="ffmpeg", index=0, api_key=None):
    """Download a real portrait scene photograph from Pexels."""
    api_key = (api_key or os.environ.get("PEXELS_API_KEY", "")).strip()
    if not api_key:
        raise PipelineError("PEXELS_API_KEY is required for real scene images")

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    query = str(description).strip()
    if not query:
        raise PipelineError("Scene description is empty")

    params = urllib.parse.urlencode({
        "query": query,
        "per_page": 15,
        "orientation": "portrait",
    })
    request = urllib.request.Request(
        "https" + "://" + "api.pexels.com" + "/v1/search?" + params,
        headers={"Authorization": api_key},
    )

    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            data = json.loads(response.read().decode("utf-8"))

        photos = data.get("photos", [])
        if not photos:
            raise PipelineError(f"No Pexels photographs found for: {query}")

        photo = photos[index % len(photos)]
        image_url = photo.get("src", {}).get("portrait")
        if not image_url:
            raise PipelineError("Pexels photograph has no portrait image URL")

        image_request = urllib.request.Request(
            image_url,
            headers={"User-Agent": "YODDHA-X77/1.0"},
        )
        with urllib.request.urlopen(image_request, timeout=60) as response:
            image_data = response.read()

        if len(image_data) < 1024:
            raise PipelineError("Downloaded scene photograph is invalid")

        temporary = destination.with_name(destination.stem + "_pexels.jpg")
        try:
            temporary.write_bytes(image_data)
            _run_media([
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(temporary),
                "-vf", "scale=540:960:force_original_aspect_ratio=increase,crop=540:960",
                "-frames:v", "1",
                str(destination),
            ])
        finally:
            temporary.unlink(missing_ok=True)

    except PipelineError:
        raise
    except Exception as error:
        raise PipelineError(
            f"Pexels scene image generation failed: {error}"
        ) from error







def _create_scene_commons_image(description, destination, index=0, ffmpeg="ffmpeg"):
    """Download a relevant openly licensed still image from Wikimedia Commons."""
    import re
    from html import unescape
    from urllib.parse import urlsplit

    query = str(description).strip()
    if not query:
        raise PipelineError("Commons image search query is empty")

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    # Reuse previously downloaded, verified openly licensed Commons photos.
    # This avoids repeated API calls and survives Commons rate limits.
    cache_root = destination.parent.parent
    cached = []
    seen_sources = set()

    for photo in sorted(cache_root.rglob("scene-*.jpg")):
        if photo.resolve() == destination.resolve():
            continue

        license_file = photo.with_name(photo.stem + ".license.txt")
        if not photo.is_file() or photo.stat().st_size < 1024:
            continue
        if not license_file.is_file():
            continue

        license_text = license_file.read_text(encoding="utf-8")
        license_lower = license_text.lower()

        if (
            "license: cc by" not in license_lower
            and "license: cc0" not in license_lower
            and "license: public domain" not in license_lower
        ):
            continue
        if "non-commercial" in license_lower or "no derivatives" in license_lower:
            continue

        source_line = next(
            (line for line in license_text.splitlines()
             if line.startswith("Source:")),
            str(photo),
        )
        if source_line in seen_sources:
            continue

        seen_sources.add(source_line)
        cached.append((photo, license_file, license_text))

    if cached:
        photo, license_file, license_text = cached[index % len(cached)]
        shutil.copy2(photo, destination)
        destination.with_name(destination.stem + ".license.txt").write_text(
            license_text, encoding="utf-8"
        )
        print(
            f"SCENE {index + 1}: VERIFIED COMMONS CACHE PHOTO "
            f"({len(cached)} available)"
        )
        return destination

    headers = {"User-Agent": "YODDHA-X77/1.0 (Nepali story video project)"}

    def clean(value):
        value = re.sub(r"<[^>]+>", " ", str(value or ""))
        return re.sub(r"\s+", " ", unescape(value)).strip()

    def allowed_license(name):
        low = str(name).lower()
        if "non-commercial" in low or "noncommercial" in low:
            return False
        if "no derivatives" in low or " cc nd" in low or low.endswith("nd"):
            return False
        return (
            "public domain" in low
            or "cc0" in low
            or "cc by" in low
            or "cc-by" in low
        )

    ascii_terms = [
        word for word in re.findall(r"[a-z0-9]+", query.lower())
        if len(word) >= 4
    ]
    search_terms = []
    if ascii_terms:
        search_terms.append("Nepal " + " ".join(ascii_terms[:5]))
    search_terms.extend(["Nepal landscape", "Nepal village"])

    candidates = []
    seen = set()

    for search_term in search_terms:
        params = urllib.parse.urlencode({
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": search_term,
            "gsrnamespace": 6,
            "gsrlimit": 40,
            "prop": "imageinfo",
            "iiprop": "url|mime|extmetadata",
            "iiurlwidth": 1200,
        })
        api_url = "https://commons.wikimedia.org/w/api.php?" + params
        request = urllib.request.Request(api_url, headers=headers)

        with urllib.request.urlopen(request, timeout=45) as response:
            data = json.loads(response.read().decode("utf-8"))

        for page in data.get("query", {}).get("pages", {}).values():
            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata", {})
            mime = info.get("mime", "")
            license_name = meta.get("LicenseShortName", {}).get("value", "")
            url = info.get("thumburl") or info.get("url", "")
            title = page.get("title", "")

            if (
                mime not in {"image/jpeg", "image/png", "image/webp"}
                or not url.startswith("https://")
                or not allowed_license(license_name)
                or url in seen
            ):
                continue

            host = urlsplit(url).hostname or ""
            if not (
                host == "commons.wikimedia.org"
                or host.endswith(".wikimedia.org")
            ):
                continue

            title_words = set(re.findall(r"[a-z0-9]+", title.lower()))
            score = len(set(ascii_terms) & title_words)
            candidates.append((score, {
                "url": url,
                "title": title,
                "license": license_name,
                "artist": clean(meta.get("Artist", {}).get("value", "")),
                "credit": clean(meta.get("Credit", {}).get("value", "")),
                "attribution": clean(meta.get("Attribution", {}).get("value", "")),
            }))
            seen.add(url)

        if candidates:
            break

    if not candidates:
        raise PipelineError("No openly licensed Commons photograph found for: " + query)

    candidates.sort(key=lambda item: item[0], reverse=True)
    chosen = candidates[index % len(candidates)][1]

    source = destination.with_name(destination.stem + ".commons-source")
    try:
        request = urllib.request.Request(chosen["url"], headers=headers)
        with urllib.request.urlopen(request, timeout=90) as response:
            with source.open("wb") as output:
                shutil.copyfileobj(response, output, 1024 * 1024)

        if source.stat().st_size < 1024:
            raise PipelineError("Commons photograph download is empty")

        subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(source),
                "-vf", "scale=540:960:force_original_aspect_ratio=increase,crop=540:960",
                "-frames:v", "1",
                str(destination),
            ],
            check=True, capture_output=True, text=True, timeout=120,
        )

        if not destination.is_file() or destination.stat().st_size < 1024:
            raise PipelineError("Commons photograph conversion failed")

        destination.with_name(destination.stem + ".license.txt").write_text(
            "Source: " + chosen["title"] + "\n"
            + "License: " + chosen["license"] + "\n"
            + "Artist: " + chosen["artist"] + "\n"
            + "Credit: " + chosen["credit"] + "\n"
            + "Attribution: " + chosen["attribution"] + "\n"
            + "Original URL: " + chosen["url"] + "\n"
            + (
                "License URL: https://creativecommons.org/licenses/by/3.0/\n"
                if chosen["license"] == "CC BY 3.0" else ""
            ),
            encoding="utf-8",
        )
        return destination
    finally:
        source.unlink(missing_ok=True)


def _archive_video_license(license_url):
    """Return an explicitly supported, attribution-required Archive license."""
    normalized = str(license_url or "").strip().lower().rstrip("/")
    supported = {
        "http://creativecommons.org/licenses/by/3.0": "CC BY 3.0",
        "https://creativecommons.org/licenses/by/3.0": "CC BY 3.0",
        "http://creativecommons.org/licenses/by/4.0": "CC BY 4.0",
        "https://creativecommons.org/licenses/by/4.0": "CC BY 4.0",
    }
    return supported.get(normalized)


def _create_scene_video(description, destination, api_key, index=0):
    """Download relevant openly licensed footage and convert it to MP4."""
    import re
    from html import unescape
    from urllib.parse import urlsplit

    query = str(description).strip()
    if not query:
        raise PipelineError("Scene description is empty")

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    # Prefer verified real Nepal footage for Himalayan/mountain scenes.
    words = set(re.findall(r"[a-z]+", query.lower()))
    # This exact Rasuwa clip is only valid for Rasuwa/Langtang scenes.
    use_rasuwa = (
        "rasuwa" in words
        or "langtang" in words
        or any(term in query.lower() for term in ("रसुवा", "लाङटाङ"))
    )

    headers = {"User-Agent": "YODDHA-X77/1.0"}
    chosen = None

    def get_commons_pages(params):
        api_url = (
            "https" + "://" + "commons.wikimedia.org"
            + "/w/api.php?" + urllib.parse.urlencode(params)
        )
        request = urllib.request.Request(api_url, headers=headers)

        for attempt in range(4):
            try:
                with urllib.request.urlopen(request, timeout=45) as response:
                    data = json.loads(response.read().decode("utf-8"))

                api_error = data.get("error", {})
                error_code = api_error.get("code", "")

                if error_code == "cirrussearch-too-busy-error":
                    if attempt == 3:
                        raise PipelineError(
                            "Wikimedia Commons search remained busy after retries"
                        )
                    delay = min(2 ** (attempt + 1), 30)
                    print(
                        f"COMMONS SEARCH BUSY: retrying in {delay}s "
                        f"(attempt {attempt + 2}/4)"
                    )
                    time.sleep(delay)
                    continue

                if api_error:
                    raise PipelineError(
                        "Wikimedia Commons API error: "
                        + str(error_code)
                    )

                return data

            except urllib.error.HTTPError as error:
                if error.code != 429 or attempt == 3:
                    raise
                retry_after = error.headers.get("Retry-After", "")
                try:
                    delay = float(retry_after)
                except (TypeError, ValueError):
                    delay = 2 ** (attempt + 1)
                delay = min(max(delay, 1.0), 30.0)
                print(
                    f"COMMONS RATE LIMIT: retrying in {delay:g}s "
                    f"(attempt {attempt + 2}/4)"
                )
                time.sleep(delay)

            except urllib.error.URLError:
                if attempt == 3:
                    raise
                delay = min(2 ** (attempt + 1), 30)
                print(
                    f"COMMONS CONNECTION ISSUE: retrying in {delay}s "
                    f"(attempt {attempt + 2}/4)"
                )
                time.sleep(delay)

        raise PipelineError("Wikimedia Commons retries exhausted")

    def clean(value):
        value = re.sub(r"<[^>]+>", " ", str(value or ""))
        return re.sub(r"\s+", " ", unescape(value)).strip()

    def allowed_license(name):
        low = str(name).lower()
        if "non-commercial" in low or "noncommercial" in low:
            return False
        if "nd" in low or "no derivatives" in low:
            return False
        return (
            "public domain" in low
            or "cc0" in low
            or "cc by 4.0" in low
            or "cc by-sa 4.0" in low
            or "cc by 3.0" in low
            or "cc by-sa 3.0" in low
        )

    # Exact known Nepal source, not a broad search result.
    if use_rasuwa:
        try:
            data = get_commons_pages({
                "action": "query",
                "format": "json",
                "titles": "File:Snow-capped Himalayan mountains Rasuwa.webm",
                "prop": "imageinfo",
                "iiprop": "url|mime|extmetadata",
            })
            for page in data.get("query", {}).get("pages", {}).values():
                info = (page.get("imageinfo") or [{}])[0]
                meta = info.get("extmetadata", {})
                license_name = meta.get(
                    "LicenseShortName", {}
                ).get("value", "")
                if (
                    info.get("mime", "").startswith("video/")
                    and allowed_license(license_name)
                    and info.get("url", "").startswith("https://")
                ):
                    chosen = {
                        "url": info["url"],
                        "title": page.get("title", ""),
                        "license": license_name,
                        "artist": clean(meta.get("Artist", {}).get("value", "")),
                        "credit": clean(meta.get("Credit", {}).get("value", "")),
                        "attribution": clean(
                            meta.get("Attribution", {}).get("value", "")
                        ),
                    }
        except Exception:
            chosen = None

    # Prefer real MP4 footage from Pexels when an API key is available.
    if chosen is None and api_key:
        try:
            ignored = {
                "nepal", "cinematic", "landscape", "scene", "sunrise",
                "sunset", "beautiful", "view", "footage", "the", "and",
                "with", "from", "of", "at",
            }
            scene_words = [
                word for word in re.findall(r"[a-z0-9]+", query.lower())
                if len(word) >= 3 and word not in ignored
            ]
            pexels_query = "Nepal " + " ".join(scene_words[:5])
            if not scene_words:
                pexels_query = "Nepal mountains landscape"

            pexels_url = (

                "https" + "://" + "api.pexels.com" + "/videos/search?"

                + urllib.parse.urlencode({

                    "query": pexels_query,

                    "per_page": 20,

                    "orientation": "portrait",

                })

            )

            pexels_request = urllib.request.Request(
                pexels_url,
                headers={
                    "Authorization": str(api_key).strip(),
                    "User-Agent": "YODDHA-X77/1.0",
                },
            )
            with urllib.request.urlopen(pexels_request, timeout=45) as response:
                pexels_data = json.loads(response.read().decode("utf-8"))

            videos = pexels_data.get("videos", [])
            for video in videos:
                files = [
                    item for item in video.get("video_files", [])
                    if item.get("file_type") == "video/mp4"
                    and str(item.get("link", "")).startswith("https://")
                ]
                if not files:
                    continue

                selected_file = max(
                    files,
                    key=lambda item: (
                        item.get("quality") == "hd",
                        min(int(item.get("width") or 0), 1920)
                        * min(int(item.get("height") or 0), 1920),
                    ),
                )
                artist = video.get("user", {}).get("name", "Unknown")
                chosen = {
                    "url": selected_file["link"],
                    "title": video.get("url", "Pexels video"),
                    "license": "Pexels License",
                    "artist": artist,
                    "credit": video.get("url", "Pexels"),
                    "attribution": "Video by " + artist + " on Pexels",
                }
                break

            if chosen:
                print(
                    "SCENE VIDEO SOURCE: PEXELS | "
                    + pexels_query
                )
            else:
                print("PEXELS: No MP4 footage returned; trying Commons.")
        except Exception as pexels_error:
            print(
                "PEXELS VIDEO SEARCH FAILED; trying Commons: "
                + str(pexels_error)
            )

    # Commons outages must not block the independent Archive fallback.
    try:
        # Search Commons using scene-aware English terms, including Nepali scenes.
        if chosen is None:
            scene = query.lower()

            categories = [
                (("हिमाल", "पहाड", "डाँड", "डाड", "लेक", "घुमाउरो"),
                 {"himalaya", "himalayan", "mountain", "mountains", "everest", "rasuwa"}),
                (("जंगल", "वन", "रुख", "रूख", "हरियो"),
                 {"forest", "jungle", "trees", "woods"}),
                (("मन्दिर", "मंदिर", "पूजा", "देवता", "स्तूप", "गुम्बा"),
                 {"temple", "monastery", "stupa", "buddhist", "festival"}),
                (("बाटो", "सडक", "राजमार्ग", "यात्रा"),
                 {"road", "highway", "street", "himalaya", "mountain"}),
                (("नदी", "खोला", "झरना", "ताल", "पोखरी"),
                 {"river", "waterfall", "lake", "water"}),
                (("रेल", "ट्रेन", "रेलवे"),
                 {"railway", "train", "janakpur"}),
                (("community", "together", "helping", "help",
                  "volunteer", "working together", "each other"),
                 {"community", "people", "volunteer", "helping",
                  "village", "nepal", "humanitarian"}),
                (("गाउँ", "बस्ती", "घर", "खेती", "village", "rural",
                  "walking", "farmer", "farming", "traditional village",
                  "village life", "countryside"),
                 {"village", "rural", "agriculture", "nepal",
                  "farmer", "farming", "countryside"}),
                (("इलाम",), {"himalaya", "himalayan", "mountain", "mountains"}),
                (("पोखरा",), {"pokhara", "lake", "mountain"}),
                (("काठमाडौं", "काठमाडौँ"), {"kathmandu", "nepal"}),
                (("सिन्धुली",), {"sindhuli", "road", "nepal"}),
                (("जनकपुर",), {"janakpur", "railway", "nepal"}),
                (("चितवन",), {"chitwan", "wildlife", "forest"}),
                (("लुम्बिनी",), {"lumbini", "temple", "buddhist"}),
            ]

            category_terms = set()
            for nepali_words, english_terms in categories:
                if any(word in scene for word in nepali_words):
                    category_terms.update(english_terms)

            query_words = {
                w for w in re.findall(r"[a-z0-9]+", scene)
                if len(w) >= 4
            }

            search_terms = []
            if category_terms:
                combined_terms = " OR ".join(sorted(category_terms))
                search_terms.append("filetype:video (" + combined_terms + ")")
            else:
                search_terms.extend([
                    "filetype:video Nepal landscape",
                    "filetype:video Nepal",
                ])

            candidates = []
            seen = set()

            for search_term in search_terms:
                data = get_commons_pages({
                    "action": "query",
                    "format": "json",
                    "generator": "search",
                    "gsrsearch": search_term,
                    "gsrnamespace": 6,
                    "gsrlimit": 40,
                    "prop": "imageinfo",
                    "iiprop": "url|mime|extmetadata",
                })

                for page in data.get("query", {}).get("pages", {}).values():
                    info = (page.get("imageinfo") or [{}])[0]
                    meta = info.get("extmetadata", {})
                    url = info.get("url", "")
                    mime = info.get("mime", "")
                    license_name = meta.get(
                        "LicenseShortName", {}
                    ).get("value", "")
                    title = page.get("title", "")

                    if (
                        not url.startswith("https://")
                        or not (mime.startswith("video/") or mime == "application/ogg")
                        or not allowed_license(license_name)
                        or url in seen
                    ):
                        continue

                    host = urlsplit(url).hostname or ""
                    if not host.endswith("wikimedia.org"):
                        continue

                    title_words = set(re.findall(r"[a-z0-9]+", title.lower()))
                    category_score = len(category_terms & title_words)
                    text_score = len(query_words & title_words)

                    if category_terms and category_score == 0:
                        continue
                    if not category_terms and text_score == 0:
                        continue

                    seen.add(url)
                    candidates.append((category_score * 10 + text_score, {
                        "url": url,
                        "title": title,
                        "license": license_name,
                        "artist": clean(meta.get("Artist", {}).get("value", "")),
                        "credit": clean(meta.get("Credit", {}).get("value", "")),
                        "attribution": clean(
                            meta.get("Attribution", {}).get("value", "")
                        ),
                    }))

            if candidates:
                candidates.sort(key=lambda item: item[0], reverse=True)
                chosen = candidates[index % len(candidates)][1]
                print("SCENE VIDEO SOURCE: WIKIMEDIA COMMONS | " + chosen["title"])

    except Exception as commons_error:
        print("WIKIMEDIA COMMONS UNAVAILABLE; TRYING INTERNET ARCHIVE: " + str(commons_error))
        chosen = None

    # INTERNET ARCHIVE VIDEO FALLBACK: only verified CC BY 3.0 MP4 files.
    if chosen is None:
        archive_terms = []
        scene_lower = query.lower()

        archive_categories = [
            (("हिमाल", "पहाड", "डाँड", "डाड", "लेक", "सगरमाथा",
              "एभरेस्ट", "हिमालय", "ग्लेसियर",
              "mountain", "mountains", "himalaya", "everest", "glacier", "snow"),
             ["Everest", "Himalaya", "mountain", "glacier"]),
            (("जंगल", "वन", "रुख", "रूख", "forest", "jungle", "trees"),
             ["Nepal", "forest", "jungle", "wildlife"]),
            (("नदी", "खोला", "झरना", "ताल", "पोखरी",
              "river", "waterfall", "lake", "water"),
             ["Nepal", "river", "waterfall", "lake"]),
            (("गाउँ", "बस्ती", "खेती", "किसान", "घर", "हिँड",
              "village", "rural", "farm", "farmer", "walking",
              "countryside", "traditional village", "village life"),
             ["Nepal", "village", "rural", "Nepali", "Nepalese",
              "countryside", "farmer", "farming", "agriculture",
              "traditional", "people"]),
            (("मन्दिर", "मंदिर", "गुम्बा", "स्तूप", "स्तुप",
              "temple", "monastery", "stupa"),
             ["Nepal", "temple", "monastery", "Buddhist"]),
        ]

        for nepali_terms, english_terms in archive_categories:
            if any(term in scene_lower for term in nepali_terms):
                archive_terms = english_terms
                break

        # Broad fallback for scenes without a matching category.
        if not archive_terms:
            archive_terms = [
                "people", "family", "daily life", "street",
                "village", "documentary", "Nepal",
            ]

        if archive_terms:
            try:
                clauses = []
                for term in archive_terms:
                    safe_term = term.replace('"', "")
                    clauses.append(
                        f'title:"{safe_term}" OR '
                        f'subject:"{safe_term}" OR '
                        f'description:"{safe_term}"'
                    )

                search_params = urllib.parse.urlencode({
                    "q": "mediatype:movies AND (" + " OR ".join(clauses) + ")",
                    "fl[]": ["identifier", "title"],
                    "rows": 100,
                    "page": 1,
                    "output": "json",
                }, doseq=True)

                search_url = (
                    "https://archive.org/advancedsearch.php?"
                    + search_params
                )
                search_request = urllib.request.Request(
                    search_url, headers=headers
                )

                with urllib.request.urlopen(
                    search_request, timeout=45
                ) as response:
                    search_data = json.loads(
                        response.read().decode("utf-8")
                    )

                archive_candidates = []
                docs = (
                    search_data.get("response", {}).get("docs", [])
                )
                print(
                    "INTERNET ARCHIVE SEARCH: "
                    + str(len(docs)) + " records for "
                    + ", ".join(archive_terms)
                )

                # Inspect more records to avoid missing relevant footage.
                for doc in docs[:40]:
                    identifier = str(doc.get("identifier", "")).strip()
                    if not identifier or not re.fullmatch(
                        r"[A-Za-z0-9._-]+", identifier
                    ):
                        continue

                    metadata_url = (
                        "https://archive.org/metadata/"
                        + urllib.parse.quote(identifier, safe="")
                    )
                    metadata_request = urllib.request.Request(
                        metadata_url, headers=headers
                    )

                    try:
                        with urllib.request.urlopen(
                            metadata_request, timeout=30
                        ) as response:
                            metadata_data = json.loads(
                                response.read().decode("utf-8")
                            )
                    except Exception as metadata_error:
                        print(
                            "INTERNET ARCHIVE METADATA SKIPPED: "
                            + identifier + " | " + str(metadata_error)
                        )
                        continue

                    metadata = metadata_data.get("metadata", {})
                    license_url = str(
                        metadata.get("licenseurl", "")
                    ).strip().lower().rstrip("/")

                    # Accept attribution-required CC BY 3.0/4.0 only.
                    # Reject NC, ND, ShareAlike and unknown licenses.
                    archive_license = _archive_video_license(license_url)
                    if not archive_license:
                        continue

                    creator = clean(metadata.get("creator", ""))
                    title = clean(metadata.get("title", ""))
                    description_text = clean(
                        metadata.get("description", "")
                    )
                    raw_subjects = metadata.get("subject", [])
                    if isinstance(raw_subjects, list):
                        subjects_text = " ".join(
                            clean(item) for item in raw_subjects
                        )
                    else:
                        subjects_text = clean(raw_subjects)
                    searchable_text = (
                        title + " " + description_text + " "
                        + subjects_text
                    ).lower()

                    score = sum(
                        1 for term in archive_terms
                        if term.lower() in searchable_text
                    )
                    if score == 0 or not creator or not title:
                        continue

                    mp4_files = []
                    for archive_file in metadata_data.get("files", []):
                        filename = str(
                            archive_file.get("name", "")
                        )
                        if not filename.lower().endswith(".mp4"):
                            continue

                        try:
                            size = int(archive_file.get("size", 0))
                            duration = float(
                                archive_file.get("length", 0)
                            )
                        except (TypeError, ValueError):
                            continue

                        # Keep downloads manageable and require
                        # a real video duration.
                        if (
                            size < 1024 * 1024
                            or size > 250 * 1024 * 1024
                            or duration < 8
                        ):
                            continue

                        mp4_files.append({
                            "name": filename,
                            "size": size,
                            "duration": duration,
                        })

                    if not mp4_files:
                        continue

                    mp4_files.sort(key=lambda item: item["size"])
                    selected = mp4_files[0]
                    download_url = (
                        "https://archive.org/download/"
                        + urllib.parse.quote(identifier, safe="")
                        + "/"
                        + urllib.parse.quote(
                            selected["name"], safe=""
                        )
                    )

                    archive_candidates.append((
                        score,
                        selected["size"],
                        {
                            "url": download_url,
                            "title": title,
                            "license": archive_license,
                            "artist": creator,
                            "credit": (
                                creator + " | " + title
                                + " | https://archive.org/details/"
                                + identifier
                            ),
                            "attribution": (
                                "Video by " + creator + ": " + title
                                + " (Internet Archive, " + archive_license
                                + "; " + license_url + ")"
                            ),
                        },
                    ))

                if archive_candidates:
                    archive_candidates.sort(
                        key=lambda item: (-item[0], item[1])
                    )
                    chosen = archive_candidates[
                        index % len(archive_candidates)
                    ][2]
                    print(
                        "SCENE VIDEO SOURCE: INTERNET ARCHIVE | "
                        + chosen["title"]
                    )
                else:
                    print(
                        "INTERNET ARCHIVE: No relevant verified "
                        "CC BY 3.0 MP4 found."
                    )

            except Exception as archive_error:
                print(
                    "INTERNET ARCHIVE SEARCH FAILED: "
                    + str(archive_error)
                )

    if chosen is None:
        raise PipelineError(
            "No relevant openly licensed video found from Pexels, Commons, or Internet Archive for scene: "
            + query
        )

    source = destination.with_name(destination.stem + ".source")
    converted = destination.with_name(destination.stem + ".converted.mp4")

    try:
        request = urllib.request.Request(chosen["url"], headers=headers)
        with urllib.request.urlopen(request, timeout=120) as response:
            with source.open("wb") as output:
                shutil.copyfileobj(response, output, 1024 * 1024)

        if source.stat().st_size < 1024:
            raise PipelineError("Downloaded source video is empty")

        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(source),
                "-map", "0:v:0", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "veryfast",
                "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-movflags", "+faststart", str(converted),
            ],
            check=True, capture_output=True, text=True, timeout=300,
        )

        probe = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(converted),
            ],
            check=True, capture_output=True, text=True, timeout=30,
        )
        if float(probe.stdout.strip() or "0") <= 0:
            raise PipelineError("Converted video has invalid duration")

        converted.replace(destination)

        license_path = destination.with_name(
            destination.stem + ".license.txt"
        )
        license_path.write_text(
            "Source: " + chosen["title"] + "\n"
            + "License: " + chosen["license"] + "\n"
            + "Artist: " + chosen["artist"] + "\n"
            + "Credit: " + chosen["credit"] + "\n"
            + "Attribution: " + chosen["attribution"] + "\n"
            + "Original URL: " + chosen["url"] + "\n",
            encoding="utf-8",
        )

        return destination

    except Exception:
        if converted.exists():
            converted.unlink()
        raise
    finally:
        if source.exists():
            source.unlink()

def _require_publish_credentials(settings):
    if not settings.youtube_client_secrets.is_file():
        raise PipelineError(
            f"YouTube OAuth client file missing: {settings.youtube_client_secrets}. "
            "Create a new Google OAuth Desktop App client first."
        )
    if not settings.youtube_token.is_file():
        raise PipelineError(
            f"YouTube authorized-user token missing: {settings.youtube_token}. "
            "Provide YOUTUBE_TOKEN_JSON before starting a publish run."
        )
    try:
        token = json.loads(settings.youtube_token.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PipelineError("YouTube token JSON is invalid") from error
    if not isinstance(token, dict) or not isinstance(token.get("refresh_token"), str) or not token["refresh_token"].strip():
        raise PipelineError(
            "YouTube token JSON must contain an authorized-user refresh_token "
            "for non-interactive publishing."
        )
    if not settings.youtube_channel_id:
        raise PipelineError(
            "YOUTUBE_CHANNEL_ID is not configured. Set it to the exact channel "
            "authorized for publishing; the channel is verified before GPU work."
        )



def _upload_once(store, digest, platform, upload):
    previous = store.uploads().get(digest, {}).get(platform, {})
    status = previous.get("status")
    remote_id = previous.get("video_id") or previous.get("publish_id")

    if status == "uploaded" and remote_id:
        return previous

    if status in {"in_progress", "uploading", "uploaded", "uploaded_unverified"} and not remote_id:
        raise PipelineError(
            f"Upload for {platform} has no remote ID and could duplicate content"
        )

    return upload(remote_id)


def _add_channel_open_close(story):
    """Ensure every full narration has a branded welcome and a spoken Like/Share/Subscribe close."""
    narration = str(story.get("narration", "")).strip()
    if not narration:
        raise PipelineError("Cannot add channel intro/outro to empty narration")

    welcome = "नमस्कार! तपाईं हेर्दै हुनुहुन्छ YODDHA-X77—जहाँ हरेक कथाले मन छुन्छ।"
    call_to_action = (
        "यदि यो कथाले तपाईंको मन छोयो भने Like गर्नुहोस्, "
        "आफ्ना प्रियजनसँग Share गर्नुहोस्, र यस्तै कथाका लागि "
        "YODDHA-X77 Subscribe गर्न नभुल्नुहोला।"
    )
    if "YODDHA-X77—जहाँ हरेक कथाले मन छुन्छ" not in narration:
        # Preserve the generated dramatic first sentence as the cold open.
        match = __import__("re").search(r"[।!?]", narration)
        if match:
            narration = narration[:match.end()] + "\n\n" + welcome + narration[match.end():]
        else:
            narration = welcome + "\n\n" + narration
    if "Subscribe गर्न नभुल्नुहोला" not in narration:
        narration = narration.rstrip() + "\n\n" + call_to_action
    story["narration"] = narration
    return story


def _create_video_thumbnail(settings, story, video_paths, story_directory, story_file):
    """Extract a landscape custom thumbnail from a real generated video scene."""
    if story.get("thumbnail") or not video_paths:
        return
    source = Path(video_paths[0])
    if not source.is_file():
        raise PipelineError("Cannot create YouTube thumbnail: first generated scene is missing")
    destination = story_directory / "thumbnail.png"
    _run_media([
        settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-ss", "2.5", "-i", str(source),
        "-frames:v", "1",
        "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720",
        "-q:v", "2", str(destination),
    ])
    if not destination.is_file() or destination.stat().st_size < 1024:
        raise PipelineError("YouTube thumbnail extraction failed or produced an empty image")
    story["thumbnail"] = str(destination)
    story_file.write_text(
        json.dumps(story, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _youtube_description(story, is_short=False):
    """Build a complete Nepali, story-specific description with relevant hashtags."""
    title = str(story.get("title", "नेपाली भावनात्मक कथा")).strip()
    category = str(story.get("category", "नेपाली कथा")).strip()
    narration = " ".join(str(story.get("narration", "")).split())
    excerpt = narration[:1200].rsplit(" ", 1)[0] if len(narration) > 1200 else narration
    topic = str(story.get("trend_inspiration", "")).strip()
    lines = [
        f"{title} — एउटा मौलिक नेपाली {category}।",
        "",
        excerpt or "माया, परिवार, त्याग र जीवनका भावनाले भरिएको मौलिक कथा।",
    ]
    if topic:
        lines.extend(["", f"कथाको प्रेरणा: {topic}"])
    if story.get("episode_number") and story.get("episode_count"):
        lines.extend([
            "",
            f"यो कथाको भाग {story['episode_number']}/{story['episode_count']} हो।",
            "अर्को भागमा यही कथा निरन्तर अघि बढ्छ।",
        ])
    lines.extend([
        "",
        "यो भिडियो मनोरञ्जन तथा कथावाचनका लागि तयार गरिएको मौलिक AI-assisted 3D animated कथा हो।",
        "यस्तै नेपाली भावनात्मक कथाहरूका लागि YODDHA-X77 च्यानल Subscribe गर्नुहोस्।",
        "",
        "#NepaliStory #EmotionalStory #HeartTouchingStory #3DAnimation #NepaliKatha #YODDHAX77",
    ])
    if is_short:
        lines.append("#Shorts #YouTubeShorts")
    return "\n".join(lines)[:5000]


def _publish_youtube(settings, store, story, video_path, is_short=False):
    if settings.youtube_privacy_status not in {"private", "unlisted", "public"}:
        raise PipelineError("Invalid YOUTUBE_PRIVACY_STATUS")

    _require_publish_credentials(settings)
    digest = content_hash(video_path)
    previous = store.uploads().get(digest, {}).get("youtube", {})

    if previous.get("status") == "uploaded" and previous.get("video_id"):
        thumbnail = Path(story.get("thumbnail", ""))
        if not is_short and thumbnail.is_file():
            service = build_youtube_service(settings.youtube_client_secrets, settings.youtube_token)
            upload_youtube_thumbnail(service, previous["video_id"], thumbnail)
        return {
            **previous,
            "url": previous.get(
                "url",
                f"https://www.youtube.com/watch?v={previous['video_id']}",
            ),
        }

    if previous and not previous.get("video_id"):
        raise PipelineError(
            "Previous YouTube upload has no verified video ID. "
            "Check YouTube Studio before retrying to avoid duplicate uploads."
        )

    service = build_youtube_service(
        settings.youtube_client_secrets,
        settings.youtube_token
    )

    def remember(video_id):
        store.update_upload(
            digest, "youtube",
            {"status": "uploaded_unverified", "video_id": video_id}
        )

    result = upload_youtube(
        service,
        video_path,
        story["title"],
        _youtube_description(story, is_short=is_short),
        privacy_status=settings.youtube_privacy_status,
        existing_video_id=previous.get("video_id"),
        on_uploaded=remember,
    )
    store.update_upload(digest, "youtube", result)
    thumbnail = Path(story.get("thumbnail", ""))
    if not is_short and thumbnail.is_file():
        upload_youtube_thumbnail(service, result["video_id"], thumbnail)
    return result





def _create_youtube_shorts(settings, story, video_path):
    """Create exactly one portrait YouTube Short from the master video."""
    probe = subprocess.run(
        [
            settings.ffprobe, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ],
        check=True, capture_output=True, text=True,
    )
    duration = float(probe.stdout.strip())
    short_duration = min(55.0, duration)

    if duration < 15:
        raise PipelineError("Master video is too short to create a YouTube Short")

    # Use one central excerpt; never create duplicate Shorts.
    start = max(0.0, min(duration - short_duration, duration * 0.12))
    destination = Path(video_path).parent / "short-1.mp4"

    _run_media([
        settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}", "-i", str(video_path),
        "-t", f"{short_duration:.3f}",
        "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart",
        str(destination),
    ])

    if not destination.is_file() or destination.stat().st_size < 1024:
        raise PipelineError("YouTube Short was not created correctly")

    validate_video(
        destination, settings.ffprobe,
        ffmpeg=settings.ffmpeg, max_duration=180,
    )
    print("YOUTUBE SHORT: VERIFIED")
    return [destination]


def _publish_youtube_shorts(settings, store, story, video_path):
    """Publish exactly one Short."""
    short_paths = _create_youtube_shorts(settings, story, video_path)
    short_story = dict(story)
    short_story["title"] = f"{story['title']} #Shorts"[:100]

    result = _publish_youtube(
        settings, store, short_story, short_paths[0], is_short=True
    )
    print(f"YOUTUBE SHORT: {result.get('status')}")
    return [{
        "part": 1,
        "video": str(short_paths[0]),
        **result,
    }]


def _create_youtube_episode_parts(settings, story, video_path, short_mode=False):
    """Return a short master unchanged or split a validated long master into episodes."""
    duration = media_duration(Path(video_path), settings.ffprobe)
    if short_mode:
        if not 75 <= duration <= 135:
            raise PipelineError(f"Short master must be 75–135s; got {duration:.1f}s")
        validate_video(
            Path(video_path), settings.ffprobe, ffmpeg=settings.ffmpeg,
            min_duration=75, max_duration=135,
        )
        print(f"YOUTUBE SHORT FILM: VERIFIED ({duration:.1f}s)")
        return [Path(video_path)]
    if not 480 <= duration <= 600:
        raise PipelineError(
            f"Episode splitting requires a validated 8–10 minute master; got {duration:.1f}s"
        )

    part_count = math.ceil(duration / 180.0)
    if part_count < 2:
        raise PipelineError("Episode splitting unexpectedly produced fewer than two parts")
    part_duration = duration / part_count
    if not 60 <= part_duration <= 180:
        raise PipelineError(
            f"Cannot split {duration:.1f}s master into 1–3 minute episodes"
        )

    directory = Path(video_path).parent
    parts = []
    for index in range(part_count):
        start = index * part_duration
        destination = directory / f"episode-part-{index + 1:02}.mp4"
        _run_media([
            settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{start:.3f}", "-i", str(video_path),
            "-t", f"{part_duration:.3f}",
            "-map", "0:v:0", "-map", "0:a:0?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", str(destination),
        ])
        if not destination.is_file() or destination.stat().st_size < 1024:
            raise PipelineError(f"YouTube episode part {index + 1} is missing or empty")
        validate_video(
            destination, settings.ffprobe, ffmpeg=settings.ffmpeg,
            min_duration=60, max_duration=180,
        )
        parts.append(destination)
        print(
            f"YOUTUBE EPISODE PART {index + 1}/{part_count}: "
            f"VERIFIED ({media_duration(destination, settings.ffprobe):.1f}s)"
        )
    return parts


def _episode_story(story, index, count):
    """Create unique title, description context, and thumbnail metadata per episode."""
    result = dict(story)
    title = str(story.get("title", "नेपाली भावनात्मक कथा")).strip()
    result["title"] = f"{title} | भाग {index + 1}/{count}"[:100]
    words = str(story.get("narration", "")).split()
    start = round(len(words) * index / count)
    end = round(len(words) * (index + 1) / count)
    result["narration"] = " ".join(words[start:end])
    result["episode_number"] = index + 1
    result["episode_count"] = count
    return result


def _create_episode_thumbnail(settings, video_path, destination):
    """Extract a separate clean 16:9 thumbnail from each episode's AI footage."""
    _run_media([
        settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-ss", "2.5", "-i", str(video_path),
        "-frames:v", "1",
        "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720",
        "-q:v", "2", str(destination),
    ])
    if not destination.is_file() or destination.stat().st_size < 1024:
        raise PipelineError(f"Episode thumbnail generation failed: {destination.name}")
    return destination


def _generate_long_ai_story(settings, story_style, story_topic):
    minimum_words = 1200
    last_word_count = 0

    for attempt in range(3):
        topic = story_topic
        if attempt > 0:
            feedback = (
                f" अघिल्लो प्रयासमा कथा {last_word_count} शब्दको मात्र भयो। "
                "यसपटक कम्तीमा १२०० देखि १४०० नेपाली शब्द लेख्नुहोस्। "
                "घटना, संवाद, पात्र र अन्त्य विस्तार गर्नुहोस्।"
            )
            topic = (story_topic or "मौलिक नेपाली कथा") + feedback

        story = generate_ai_story(
            settings.openai_base_url,
            settings.openai_api_key,
            settings.openai_model,
            story_style,
            topic,
        )
        last_word_count = len(story["narration"].split())

        if last_word_count >= minimum_words:
            return story

    raise PipelineError(
        f"AI story too short after 3 attempts: {last_word_count} words"
    )

def _synthesize_narration_with_duration(text: str, destination: Path, ffprobe: str, short_mode: bool = False) -> float:
    """Generate free Nepali narration and adjust its speaking rate from measured duration."""
    # Aim well inside the allowed window. The previous 110s target left too
    # little safety margin for Edge TTS timing variation on Nepali narration.
    target_seconds = 120.0 if short_mode else 540.0
    minimum_seconds, maximum_seconds = (75.0, 135.0) if short_mode else (480.0, 600.0)
    current_rate = 8
    edge_voice(text, destination, rate=f"{current_rate:+d}%")
    duration = media_duration(destination, ffprobe)

    # Measure every render and make bounded, progressively faster/slower retries.
    # A short-form story must pass the measured duration gate before GPU work begins.
    for attempt in range(6):
        if minimum_seconds <= duration <= maximum_seconds:
            print(
                f"NARRATION DURATION: VERIFIED ({duration:.1f}s; "
                f"target {target_seconds:.0f}s; attempt {attempt + 1}/7)"
            )
            return duration

        estimated_rate = round(
            ((1.0 + current_rate / 100.0) * duration / target_seconds - 1.0) * 100
        )
        next_rate = max(-5, min(50, estimated_rate))
        if next_rate == current_rate:
            next_rate = max(
                -5, min(50, current_rate + (3 if duration > maximum_seconds else -3))
            )
        if next_rate == current_rate:
            break

        current_rate = next_rate
        print(
            f"NARRATION PACING RETRY {attempt + 1}/6: "
            f"measured {duration:.1f}s; retrying at {current_rate:+d}%"
        )
        edge_voice(text, destination, rate=f"{current_rate:+d}%")
        duration = media_duration(destination, ffprobe)

    if not minimum_seconds <= duration <= maximum_seconds:
        raise PipelineError(
            f"Narration audio is {duration:.1f}s after measured TTS pacing retries; "
            f"{'short-form production requires 75–135 seconds. ' if short_mode else 'long-form production requires 8–10 minutes (480–600s). '}"
            "Refusing to spend GPU time on an incorrectly sized story."
        )
    return duration


def run_pipeline(settings: Settings, publish=False):
    if settings.dry_run and publish:
        raise PipelineError("Dry-run mode cannot publish videos")

    if settings.dry_run:
        directory, images, voice = _create_dry_run_assets(settings)
        video = directory / "preview.mp4"
        render_video(DRY_RUN_STORY, images, voice, video, settings.ffmpeg, settings.ffprobe)
        validation = validate_video(video, settings.ffprobe, ffmpeg=settings.ffmpeg)
        return {
            "status": "dry_run_validated",
            "video": str(video),
            "validation": validation,
            "published": False,
        }

    if settings.image_fallback == "stock":
        raise PipelineError(
            "Stock footage fallback is disabled by the YODDHA-X77 AI-only policy. "
            "Configure a supported AI video provider; never substitute downloaded footage."
        )

    if settings.video_provider == "kaggle":
        require_kaggle_credentials()
        KaggleWanVideoProvider().validate_free_gpu_configuration()
    if publish:
        _require_publish_credentials(settings)
        verify_youtube_access(
            settings.youtube_client_secrets,
            settings.youtube_token,
            settings.youtube_channel_id,
        )

    settings.require_production_credentials()

    settings.output_directory.mkdir(parents=True, exist_ok=True)
    store = StateStore(settings.state_directory)
    short_mode = os.environ.get("YODDHA_SHORT_MODE", "false").strip().lower() in {"1", "true", "yes"}

    kaggle_story_file = os.environ.get("KAGGLE_STORY_FILE", "").strip()
    if settings.image_provider == "kaggle":
        if not kaggle_story_file:
            raise PipelineError("IMAGE_PROVIDER=kaggle requires KAGGLE_STORY_FILE pointing to the story JSON used by the Kaggle worker")
        try:
            story = json.loads(Path(kaggle_story_file).read_text(encoding="utf-8"))
            if (
                not isinstance(story, dict)
                or not story.get("id")
                or not story.get("title")
                or not story.get("narration")
                or not isinstance(story.get("scenes"), list)
                or not story["scenes"]
                or any(not isinstance(scene, dict) or not scene.get("description") for scene in story["scenes"])
            ):
                raise ValueError("story JSON requires id, title, narration, and scenes with descriptions")
            story.setdefault("created_at", "kaggle-import")
            story.setdefault("category", "Kaggle GPU generated")
        except (OSError, json.JSONDecodeError, ValueError) as error:
            raise PipelineError(f"Could not load Kaggle story JSON: {error}") from error
    elif settings.story_provider == "api":
        try:
            topics = fetch_trending_topics(30)
        except Exception as error:
            print(
                f"TREND SOURCE FAILED; CONTINUING OFFLINE: "
                f"{type(error).__name__}: {error}"
            )
            topics = []

        matches = filter_story_topics(topics)
        emotional_matches = [item for item in matches if item.get("story_style") == "emotional"]
        selected = random.choice(emotional_matches) if emotional_matches else None

    if settings.image_provider == "kaggle":
        pass
    elif settings.story_provider == "offline":
        # Free-only route: deterministic local Nepali story generation.
        # This path makes no external LLM/API request.
        story = generate_local_story("दुःखद भावनात्मक पारिवारिक कथा", short_mode=short_mode)
        print("STORY SOURCE: OFFLINE LOCAL NEPALI STORY ENGINE")
        print("PRODUCTION MODE: SHORT AI FILM (75–135s)" if short_mode else "PRODUCTION MODE: LONG AI FILM")
    elif settings.story_provider == "api" and settings.openai_api_key.strip():
        # Channel editorial direction: original tear-jerking family/social dramas only.
        story_style = "emotional"
        story_topic = selected["title"] if selected else None

        try:
            story = _generate_long_ai_story(settings, story_style, story_topic)
            print("STORY SOURCE: CONFIGURED AI API")
        except Exception as error:
            raise PipelineError(
                "AI story generation failed. Production is stopped; "
                "no offline fallback is permitted unless STORY_PROVIDER=offline is explicitly selected."
            ) from error
    else:
        raise PipelineError(
            "OPENAI_API_KEY is required when STORY_PROVIDER=api. Set STORY_PROVIDER=offline "
            "to use the no-paid-API story engine, or configure an explicitly approved API provider."
        )

    # Fingerprint the original generated narration before adding channel branding,
    # so the same story cannot evade duplicate detection via a changed intro/outro.
    fingerprint = story_fingerprint(story["narration"])
    if store.has_story_fingerprint(fingerprint):
        raise PipelineError("Generated story duplicates previously recorded narration")

    story = _add_channel_open_close(story)

    story_directory = settings.output_directory / story["id"]
    story_directory.mkdir(parents=True, exist_ok=True)

    story_file = story_directory / "story.json"
    story_file.write_text(
        json.dumps(story, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8"
    )

    voice_path = story_directory / "narration.mp3"
    voice_duration = _synthesize_narration_with_duration(
        story["narration"], voice_path, settings.ffprobe, short_mode=short_mode
    )
    shot_count = math.ceil(voice_duration / 5.0)
    try:
        if settings.story_provider == "offline":
            story["scenes"] = plan_motion_scenes(
                story["scenes"],
                voice_duration,
            )
            print(
                f"OFFLINE MOTION PLANNER: {len(story['scenes'])} individually prompted "
                f"action shots for {voice_duration:.1f}s narration"
            )
        else:
            story["scenes"] = generate_motion_scenes(
                settings.openai_base_url,
                settings.openai_api_key,
                settings.openai_model,
                story,
                shot_count,
            )
            print(
                f"AI MOTION SHOTS: {len(story['scenes'])} distinct story-action prompts "
                f"for {voice_duration:.1f}s narration"
            )
    except Exception as error:
        raise PipelineError(
            "Motion-shot planning failed. Production is stopped; "
            "repeating clips or substituting stock footage is forbidden."
        ) from error

    story_file.write_text(
        json.dumps(story, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"AI MOTION SHOTS: {len(story['scenes'])} distinct story-action prompts "
        f"for {voice_duration:.1f}s narration"
    )

    video_paths = []
    if settings.video_provider == "kaggle":
        video_paths = KaggleWanVideoProvider().generate(story, story_directory)
        print(f"KAGGLE WAN: VALIDATED {len(video_paths)} SCENE VIDEOS")
    elif settings.video_provider in {"replicate", "shutter"}:
        if settings.video_provider == "shutter":
            video_provider = ShutterVideoProvider(settings.shutter_bin, settings.shutter_model, settings.ffprobe)
        else:
            video_provider = ReplicateVideoProvider(settings.video_api_token, settings.video_model_version, settings.video_api_url)
        identity = story.get("character")
        if not isinstance(identity, dict):
            raise PipelineError("AI video generation requires the story's registered character identity")
        for index, scene in enumerate(story["scenes"]):
            path = story_directory / f"scene-{index + 1:03}.mp4"
            video_provider.generate(scene_prompt(scene, identity), path)
            video_paths.append(path)
            print(f"SCENE {index + 1}: GENERATED AI VIDEO")
    elif settings.image_provider == "kaggle":
        video_paths, reference_path, thumbnail_path = KaggleBundleProvider().load(
            story, story_directory
        )
        story["character_reference"] = str(reference_path)
        story["thumbnail"] = str(thumbnail_path)
        story_file.write_text(json.dumps(story, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif settings.image_provider == "sd-webui":
        provider = ImageProvider(settings.image_api_url)
        identity = story.get("character") or {
            "species": story.get("animal", "red panda"),
            "face": "rounded expressive face, warm amber eyes, small dark nose",
            "fur_colors": "species-accurate colors", "body_shape": "small compact proportions",
            "clothes": "teal waistcoat over a cream shirt", "accessories": "small red scarf and brass pendant",
        }
        reference_path = story_directory / "character-reference.png"
        provider.generate("Character turnaround portrait, " + identity_prompt(identity), reference_path, 768, 1024)
        for index, scene in enumerate(story["scenes"]):
            scene_path = story_directory / f"scene-{index + 1:03}.png"
            provider.generate(scene_prompt(scene, identity), scene_path, 768, 1024, reference_path)
            video_paths.append(scene_path)
            print(f"SCENE {index + 1}: GENERATED CINEMATIC 3D IMAGE")
        thumbnail_path = story_directory / "thumbnail.png"
        provider.generate(
            "Cinematic 3D animated story thumbnail, " + identity_prompt(identity)
            + f"; title concept: {story['title']}; bold readable composition, no text, landscape 16:9",
            thumbnail_path, 1280, 720, reference_path,
        )
        story["character_reference"] = str(reference_path)
        story["thumbnail"] = str(thumbnail_path)
        story_file.write_text(json.dumps(story, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif settings.image_fallback == "stock":
        raise PipelineError(
            "Stock footage fallback is disabled by the YODDHA-X77 AI-only policy. "
            "Configure a supported AI video provider; never substitute downloaded footage."
        )
    else:
        raise PipelineError(
            "No AI scene provider is configured. Use VIDEO_PROVIDER=kaggle, "
            "VIDEO_PROVIDER=shutter, or VIDEO_PROVIDER=replicate. "
            "Production must fail rather than use stock footage or still-image slideshows."
        )


    _create_video_thumbnail(settings, story, video_paths, story_directory, story_file)

    video_path = story_directory / "final.mp4"
    render_video(
        story, video_paths, voice_path, video_path,
        settings.ffmpeg, settings.ffprobe,
        require_video_only=True,
        orientation="portrait" if short_mode else "landscape",
    )
    validation = validate_video(
        video_path, settings.ffprobe, ffmpeg=settings.ffmpeg,
        min_duration=75 if short_mode else 480,
        max_duration=135 if short_mode else 600,
        orientation="portrait" if short_mode else "landscape",
    )

    result = {
        "status": "validated",
        "story_id": story["id"],
        "title": story["title"],
        "category": story["category"],
        "trend_inspiration": story.get("trend_inspiration"),
        "video": str(video_path),
        "validation": validation,
        "published": False,
    }

    # Publish sequential 1–3 minute story episodes instead of one 8–10 minute upload.
    # Keep the master locally for audit/recovery; never publish it as a duplicate full-length movie.
    episode_paths = _create_youtube_episode_parts(settings, story, video_path, short_mode=short_mode)
    result["episode_parts"] = [str(path) for path in episode_paths]

    if publish:
        episode_results = []
        for index, episode_path in enumerate(episode_paths):
            episode_story = _episode_story(story, index, len(episode_paths))
            thumbnail_path = episode_path.parent / f"episode-part-{index + 1:02}-thumbnail.png"
            episode_story["thumbnail"] = str(
                _create_episode_thumbnail(settings, episode_path, thumbnail_path)
            )
            uploaded = _publish_youtube(
                settings, store, episode_story, episode_path, is_short=False
            )
            episode_results.append({
                "part": index + 1,
                "video": str(episode_path),
                **uploaded,
            })
        result["youtube_parts"] = episode_results
        result["youtube_shorts"] = _publish_youtube_shorts(
            settings, store, story, video_path
        )
        result["published"] = True
        result["status"] = "published"

    # Only mark the story as consumed after rendering, validation, episode splitting,
    # and (when requested) every YouTube upload have completed successfully.
    store.record_story({
        "id": story["id"],
        "created_at": story["created_at"],
        "category": story["category"],
        "title": story["title"],
        "fingerprint": fingerprint,
    })

    return result
