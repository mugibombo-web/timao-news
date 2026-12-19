
# Timao News - Multi-Source Intelligence v1.1

import urllib.request
import xml.etree.ElementTree as ET
import json
import time
import re
import unicodedata
import html

from pathlib import Path
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit, urlunsplit, urljoin, urlencode
from html.parser import HTMLParser
from difflib import SequenceMatcher

BASE = Path(__file__).resolve().parent
OUTPUT_FILE = BASE / "direct_news.json"

RETENTION_DAYS = 7
MAX_ARTICLES = 100
MAX_IMAGE_REQUESTS = 30

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept-Language": "pt-BR,pt;q=0.9"
}

feeds = {
    "GE Corinthians": "https://pox.globo.com/rss/ge/futebol/times/corinthians/",
    "GE Esportes": "https://pox.globo.com/rss/ge/",
    "Gazeta Esportiva": "https://www.gazetaesportiva.com/feed/",
    "UOL Corinthians": "https://rss.esporte.uol.com.br/futebol/clubes/corinthians.xml",
    "UOL Futebol": "https://esporte.uol.com.br/futebol/ultimas/index.xml",
    "InfoTimao": "https://www.infotimao.com.br/blog-feed.xml"
}

discovery_sources = {
    "Meu Timao": "meutimao.com.br",
    "Lance!": "lance.com.br",
    "ESPN Brasil": "espn.com.br",
    "R7 Esportes": "r7.com",
    "UOL Esporte": "uol.com.br"
}

for source, domain in discovery_sources.items():

    query = urlencode({
        "q": f"Corinthians site:{domain} when:7d",
        "hl": "pt-BR",
        "gl": "BR",
        "ceid": "BR:pt-419"
    })

    feeds[source + " Discovery"] = (
        "https://news.google.com/rss/search?" + query
    )


excluded_words = [
    "copinha",
    "copa sao paulo",
    "categorias de base",
    "categoria de base",
    "futebol de base",
    "base do corinthians",
    "time de base",
    "equipe de base",
    "para a base",
    "na base",
    "da base",
    "filhos do terrao",
    "timaozinho",
    "primeiro contrato profissional",
    "feminino",
    "feminina",
    "brabas",
    "futsal",
    "basquete",
    "basketball",
    "nbb",
    "nba",
    "duplo duplo",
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
    "ex-tecnico do corinthians",
    "por onde andam",
    "show de roberto carlos"
]


def normalize(text):

    text = unicodedata.normalize(
        "NFKD", text or ""
    )

    text = "".join(
        char for char in text
        if not unicodedata.combining(char)
    )

    return text.lower()


def searchable(text):

    text = normalize(text)

    text = re.sub(
        r"[^a-z0-9]+", " ", text
    )

    return " ".join(text.split())


def valid_article(title, link):

    text = searchable(title + " " + link)

    if not re.search(
        r"\b(corinthians|timao|coringao)\b",
        text
    ):
        return False

    for word in excluded_words:

        pattern = (
            r"\b"
            + re.escape(searchable(word))
            + r"\b"
        )

        if re.search(pattern, text):
            return False

    if re.search(
        r"\b(?:sub|under|u)\s*\d{1,2}\b",
        text
    ):
        return False

    if re.search(
        r"\bex\s+\w+(?:\s+\w+){0,2}\s+do corinthians\b",
        text
    ):
        return False

    return True


def clean_link(link):

    parts = urlsplit(link.strip())

    query = parts.query

    if not (
        parts.netloc == "news.google.com"
        or not parts.path
        or parts.path == "/"
    ):
        query = ""

    return urlunsplit((
        parts.scheme,
        parts.netloc.lower(),
        parts.path.rstrip("/"),
        query,
        ""
    ))


def clean_title(title):

    return searchable(title)


def article_date(article):

    published = article.get("published", "")

    try:

        date = parsedate_to_datetime(published)

    except Exception:

        try:

            date = datetime.fromisoformat(
                published.replace("Z", "+00:00")
            )

        except Exception:
            return 0

    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)

    return date.timestamp()


def fetch(url, timeout=15, limit=4000000):

    request = urllib.request.Request(
        url,
        headers=HEADERS
    )

    with urllib.request.urlopen(
        request,
        timeout=timeout
    ) as response:

        return response.read(limit)


def valid_image(url):

    if not url:
        return False

    if not url.startswith(
        ("https://", "http://")
    ):
        return False

    lower = url.lower()

    if any(word in lower for word in [
        "favicon",
        "placeholder",
        "default-logo",
        "tracking-pixel",
        "gravatar",
        "logo-google"
    ]):
        return False

    return True


class ImageParser(HTMLParser):

    def __init__(self):

        super().__init__()
        self.images = {}

    def handle_starttag(self, tag, attrs):

        if tag != "meta":
            return

        attrs = dict(attrs)

        key = (
            attrs.get("property")
            or attrs.get("name")
            or ""
        ).lower()

        if key in [
            "og:image",
            "og:image:secure_url",
            "twitter:image",
            "twitter:image:src"
        ]:

            content = attrs.get("content", "")

            if content:
                self.images[key] = content


def get_feed_image(article, link):

    for element in article.iter():

        tag = element.tag.split("}")[-1]

        url = element.get("url", "")

        media_type = element.get("type", "")
        medium = element.get("medium", "")

        if valid_image(url):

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

    for element in article.iter():

        tag = element.tag.split("}")[-1]

        if tag not in (
            "description", "encoded", "content"
        ):
            continue

        content = html.unescape(
            element.text or ""
        )

        matches = re.findall(
            r'<img[^>]+src=["\']([^"\']+)["\']',
            content,
            re.IGNORECASE
        )

        for match in matches:

            image = urljoin(link, match)

            if valid_image(image):
                return image

    return None


def get_page_image(link):

    if urlsplit(link).netloc == "news.google.com":
        return None

    try:

        data = fetch(
            link,
            timeout=8,
            limit=600000
        )

        parser = ImageParser()

        parser.feed(
            data.decode("utf-8", errors="ignore")
        )

        for key in [
            "og:image:secure_url",
            "og:image",
            "twitter:image",
            "twitter:image:src"
        ]:

            image = parser.images.get(key)

            if image:

                image = urljoin(
                    link, html.unescape(image)
                )

                if valid_image(image):
                    return image

    except Exception as error:

        print("Image unavailable:", error)

    return None


def load_existing_news():

    if not OUTPUT_FILE.exists():
        return []

    with open(
        OUTPUT_FILE, "r", encoding="utf-8"
    ) as file:

        data = json.load(file)

    if not isinstance(data, list):
        raise ValueError("Invalid news database")

    return [
        item for item in data
        if isinstance(item, dict)
    ]


now = datetime.now(timezone.utc)

cutoff = (
    now - timedelta(days=RETENTION_DAYS)
).timestamp()

news = []

seen_links = {}
seen_titles = {}

successful_feeds = 0
failed_feeds = 0
new_articles = 0
rejected = 0
duplicates = 0


def is_discovery(article):

    return (
        urlsplit(
            article.get("link", "")
        ).netloc == "news.google.com"
    )


def add_article(article):

    global duplicates

    title = article.get("title", "")
    link = article.get("link", "")

    if not title or not link:
        return False

    if not valid_article(title, link):
        return False

    published = article_date(article)

    if published < cutoff:
        return False

    if published > now.timestamp() + 3600:
        return False

    link_key = clean_link(link)
    title_key = clean_title(title)

    existing = seen_links.get(link_key)

    if existing is None:
        existing = seen_titles.get(title_key)

    if existing is None:

        for old in news:

            if abs(
                article_date(old) - published
            ) > 86400:
                continue

            old_title = clean_title(
                old.get("title", "")
            )

            similarity = SequenceMatcher(
                None, title_key, old_title
            ).ratio()

            if similarity >= 0.90:

                existing = old
                break

    if existing is not None:

        duplicates += 1

        if (
            is_discovery(existing)
            and not is_discovery(article)
        ):

            existing.update(article)

        elif (
            not existing.get("image")
            and article.get("image")
        ):

            existing["image"] = article["image"]

        seen_links[link_key] = existing
        seen_titles[title_key] = existing

        return False

    news.append(article)

    seen_links[link_key] = article
    seen_titles[title_key] = article

    return True


print("==============================")
print("TIMAO NEWS - VERSION 1.1")
print("MULTI-SOURCE INTELLIGENCE")
print("==============================")

existing_news = load_existing_news()

for article in existing_news:
    add_article(article)

print("Previous articles:", len(existing_news))
print("Retained articles:", len(news))


for source, url in feeds.items():

    print()
    print("Connecting to:", source)

    try:

        data = fetch(url)

        root = ET.fromstring(data)

        if root.tag.split("}")[-1] != "rss":
            raise ValueError("Not an RSS feed")

        articles = root.findall(".//item")

        successful_feeds += 1

        print("CONNECTION SUCCESSFUL")
        print("Available articles:", len(articles))

        accepted = 0

        for article in articles:

            title = html.unescape(
                article.findtext("title", "")
            ).strip()

            link = article.findtext(
                "link", ""
            ).strip()

            published = article.findtext(
                "pubDate", ""
            )

            publisher = article.findtext(
                "source", ""
            ).strip()

            actual_source = source

            if source.endswith(" Discovery"):

                actual_source = (
                    publisher
                    or source.replace(" Discovery", "")
                )

                suffix = " - " + publisher

                if publisher and title.endswith(suffix):

                    title = title[:-len(suffix)]

            if not valid_article(title, link):

                rejected += 1
                continue

            image = get_feed_image(article, link)

            item = {
                "title": title,
                "source": actual_source,
                "language": "Portuguese",
                "published": published,
                "link": link,
                "publisher_url": link,
                "image": image
            }

            if add_article(item):

                accepted += 1
                new_articles += 1

                print("NEW:", title)

        print("Accepted:", accepted)

    except Exception as error:

        failed_feeds += 1

        print("FEED FAILED:", source)
        print("Reason:", error)

    time.sleep(1)


# Sort strictly by publication time

news.sort(
    key=article_date,
    reverse=True
)

news = news[:MAX_ARTICLES]


# Retrieve missing article photos

image_requests = 0

for article in news:

    if image_requests >= MAX_IMAGE_REQUESTS:
        break

    if article.get("image"):
        continue

    if is_discovery(article):
        continue

    image_requests += 1

    image = get_page_image(
        article["link"]
    )

    if image:

        article["image"] = image

        print(
            "PHOTO FOUND:",
            article["title"]
        )

    time.sleep(0.5)


# Safely update the database

if successful_feeds > 0 and news:

    temporary_file = OUTPUT_FILE.with_suffix(".tmp")

    with open(
        temporary_file,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            news,
            file,
            ensure_ascii=False,
            indent=4
        )

    temporary_file.replace(OUTPUT_FILE)

    print("Database updated successfully")

else:

    print("Existing database preserved")


images_found = sum(
    1 for article in news
    if article.get("image")
)

print()
print("==============================")
print("COLLECTION COMPLETE")
print("Feed endpoints:", len(feeds))
print("Successful feeds:", successful_feeds)
print("Failed feeds:", failed_feeds)
print("New articles:", new_articles)
print("Duplicates:", duplicates)
print("Rejected:", rejected)
print("Total articles:", len(news))
print("Images found:", images_found)
print("==============================")
print("VAI CORINTHIANS!")
