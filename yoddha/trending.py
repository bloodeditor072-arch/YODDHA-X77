import re
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET

FEEDS = [
    (
        "YouTube/Google Trends Nepal",
        "https://trends.google.com/trending/rss?geo=NP",
    ),
    (
        "Google News Nepal",
        "https://news.google.com/rss/search?"
        + urllib.parse.urlencode({
            "q": "viral OR comedy OR entertainment Nepal when:2d",
            "hl": "ne",
            "gl": "NP",
            "ceid": "NP:ne",
        }),
    ),
]

def fetch_trending_topics(limit=15):
    results = []
    seen = set()

    for source, url in FEEDS:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                root = ET.fromstring(response.read(2_000_000))

            for item in root.findall(".//item"):
                title = re.sub(
                    r"\s+", " ", item.findtext("title", "")
                ).strip()

                if title and title.lower() not in seen:
                    seen.add(title.lower())
                    results.append({
                        "title": title,
                        "source": source,
                        "url": item.findtext("link", ""),
                    })
        except Exception as error:
            print(f"FEED WARNING [{source}]: {error}")

    return results[:limit]


if __name__ == "__main__":
    topics = fetch_trending_topics()

    print("\n========== TRENDING STORY INSPIRATION ==========")

    if not topics:
        print("TREND_FEED_UNAVAILABLE")
        print("Feed उपलब्ध भएन। इन्टरनेट जाँच गरेर फेरि प्रयास गर्नुहोस्।")
    else:
        print("TOPICS FOUND:", len(topics))
        for i, topic in enumerate(topics, 1):
            print(f"{i}. {topic['title']}")
            print("   Source:", topic["source"])
