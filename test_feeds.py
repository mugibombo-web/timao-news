
# Timao News - Direct Feed Collector v1.0

import urllib.request
import xml.etree.ElementTree as ET
import json
import time
import re
import unicodedata

from pathlib import Path
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit, urlunsplit

BASE = Path(__file__).resolve().parent
OUTPUT_FILE = BASE / "direct_news.json"

RETENTION_DAYS = 7
MAX_ARTICLES = 100

feeds = {
    "GE Corinthians": "https://pox.globo.com/rss/ge/futebol/times/corinthians/",
    "GE Esportes": "https://pox.globo.com/rss/ge/",
    "Gazeta Esportiva": "https://www.gazetaesportiva.com/feed/"
}

excluded_words = [
    "copinha",
    "copa sao paulo",
    "categorias de base",
    "categoria de base",
    "futebol de base",
    "base do corinthians",
    "time de base",
    "equipe de base",
    "feminino",
    "feminina",
    "brabas",
    "futsal",
    "basquete",
    "basketball",
    "women",
    "womens",
    "women's",
    "female",
    "youth",
    "academy",
    "junior",
    "juvenil",
    "infantil",
    "e-sports",
    "esports",
    "volei",
    "handebol",
    "ex-corinthians",
    "ex corinthians",
    "ex-jogador do corinthians",
    "ex-atacante do corinthians",
    "ex-meia do corinthians",
    "ex-zagueiro do corinthians",
    "ex-goleiro do corinthians",
    "ex-tecnico do corinthians"
]


def normalize(text):

    text = unicodedata.normalize("NFKD", text or "")

    text = "".join(
        char for char in text
        if not unicodedata.combining(char)
    )

    return text.lower()


def valid_article(title, link):

    text = normalize(title + " " + link)
    text = re.sub(r"[-_/]+", " ", text)

    if "corinthians" not in text:
        return False

    for word in excluded_words:

        word = re.sub(r"[-_/]+", " ", normalize(word))

        if re.search(
            r"\b" + re.escape(word) + r"\b",
            text
        ):
            return False

    if re.search(
        r"\b(?:sub|under|u)[\s_-]*\d{1,2}\b",
        text
    ):
        return False

    return True


def clean_link(link):

    parts = urlsplit(link.strip())

    return urlunsplit((
        parts.scheme,
        parts.netloc.lower(),
        parts.path.rstrip("/"),
        "",
        ""
    ))


def clean_title(title):

    title = normalize(title)
    title = re.sub(r"[^\w\s]", "", title)

    return " ".join(title.split())


def get_image(article):

    for element in article.iter():

        tag = element.tag.split("}")[-1]
        url = element.get("url", "")
        media_type = element.get("type", "")
        medium = element.get("medium", "")

        if not url.startswith(("https://", "http://")):
            continue

        if tag == "thumbnail":
            return url

        if tag in ("content", "enclosure"):

            if (
                media_type.startswith("image/")
                or medium == "image"
                or re.search(
                    r"\.(jpg|jpeg|png|webp)(?:$|\?)",
                    url,
                    re.IGNORECASE
                )
            ):
                return url

    return None


def article_date(article):

    published = article.get("published", "")

    try:

        date = parsedate_to_datetime(published)

        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)

        return date.timestamp()

    except Exception:

        try:

            date = datetime.fromisoformat(
                published.replace("Z", "+00:00")
            )

            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)

            return date.timestamp()

        except Exception:
            return 0


def load_existing_news():

    if not OUTPUT_FILE.exists():
        return []

    try:

        with open(
            OUTPUT_FILE, "r", encoding="utf-8"
        ) as file:

            data = json.load(file)

        if isinstance(data, list):
            return [
                item for item in data
                if isinstance(item, dict)
            ]

    except Exception as error:

        print("DATABASE READ ERROR:", error)
        raise

    return []


print("==============================")
print("TIMAO NEWS - VERSION 1.0")
print("MEN'S PROFESSIONAL FOOTBALL")
print("==============================")

now = datetime.now(timezone.utc)

cutoff = (
    now - timedelta(days=RETENTION_DAYS)
).timestamp()

existing_news = load_existing_news()

news = []
seen_links = {}
seen_titles = {}

rejected = 0
new_articles = 0
successful_feeds = 0


def add_article(article):

    title = article.get("title", "")
    link = article.get("link", "")

    if not title or not link:
        return False

    if not valid_article(title, link):
        return False

    if article_date(article) < cutoff:
        return False

    link_key = clean_link(link)
    title_key = clean_title(title)

    existing = seen_links.get(link_key)

    if existing is None:
        existing = seen_titles.get(title_key)

    if existing is not None:

        if not existing.get("image") and article.get("image"):
            existing["image"] = article["image"]

        return False

    news.append(article)

    seen_links[link_key] = article
    seen_titles[title_key] = article

    return True


# Restore previous news

for article in existing_news:
    add_article(article)

print("Previous articles:", len(existing_news))
print("Retained articles:", len(news))


# Collect new articles

for source, url in feeds.items():

    print()
    print("Connecting to:", source)

    try:

        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0"
            }
        )

        with urllib.request.urlopen(
            request, timeout=20
        ) as response:

            data = response.read()

        root = ET.fromstring(data)

        articles = root.findall(".//item")

        successful_feeds += 1

        print("CONNECTION SUCCESSFUL!")
        print("Articles available:", len(articles))

        accepted = 0

        for article in articles:

            title = article.findtext("title", "")
            link = article.findtext("link", "")
            published = article.findtext("pubDate", "")

            if not valid_article(title, link):

                rejected += 1
                continue

            image = get_image(article)

            item = {
                "title": title,
                "source": source,
                "language": "Portuguese",
                "published": published,
                "link": link,
                "publisher_url": link,
                "image": image
            }

            if add_article(item):

                accepted += 1
                new_articles += 1

                print()
                print("NEW HEADLINE:", title)
                print("Image found:", bool(image))

        print("New articles accepted:", accepted)

    except Exception as error:

        print("CONNECTION FAILED:", error)

    time.sleep(3)


# Sort strictly by publication date

news.sort(
    key=article_date,
    reverse=True
)

news = news[:MAX_ARTICLES]


# Save safely

if successful_feeds > 0:

    if news:

        temporary_file = OUTPUT_FILE.with_suffix(".tmp")

        with open(
            temporary_file, "w", encoding="utf-8"
        ) as file:

            json.dump(
                news,
                file,
                ensure_ascii=False,
                indent=4
            )

        temporary_file.replace(OUTPUT_FILE)

        print("Saved to:", OUTPUT_FILE.name)

    else:

        print("No matching news. Existing file preserved.")

else:

    print("All feeds failed. Existing database preserved.")


images_found = sum(
    1 for article in news
    if article.get("image")
)

print()
print("==============================")
print("COLLECTION COMPLETE")
print("Successful feeds:", successful_feeds)
print("New articles:", new_articles)
print("Total articles:", len(news))
print("Articles rejected:", rejected)
print("Images found:", images_found)
print("==============================")
print("VAI CORINTHIANS!")
