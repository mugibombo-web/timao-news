
# Timao News - Content Intelligence v1.2

import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
import json
import time
import re
import unicodedata
import html
import base64

from pathlib import Path
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
from urllib.parse import (
    urlsplit, urlunsplit, urljoin,
    urlencode, parse_qsl
)
from html.parser import HTMLParser
from difflib import SequenceMatcher
from concurrent.futures import ThreadPoolExecutor
from collections import Counter

# ==============================
# CONFIGURATION
# ==============================

BASE = Path(__file__).resolve().parent
OUTPUT_FILE = BASE / "direct_news.json"

RETENTION_DAYS = 7
MAX_ARTICLES = 100
MAX_IMAGE_REQUESTS = 100
MAX_WORKERS = 5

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

# ==============================
# CONTENT FILTERS
# ==============================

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
    "goleira",
    "atacante emprestada",
    "jogadora",
    "jogadoras",
    "vic albuquerque",
    "futsal",
    "basquete",
    "basketball",
    "nbb",
    "nba",
    "copa super 8",
    "arena sorocaba",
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
    "ex-jogadores de",
    "por onde andam",
    "show de roberto carlos",
    "comentario de",
    "comentarios de",
    "topicos de",
    "forum do meu timao",
    "forum",
    "enquete",
    "vote na enquete",
    "sorteio",
    "saiba como participar",
    "fundos de tela",
    "wallpaper",
    "aqui voce escolhe",
    "jogue agora",
    "zoacao do corinthians",
    "parabens liedson",
    "estadios em que o corinthians jogou",
    "corinthians elenco 2026",
    "corinthians elenco 2027",
    "ultimas do corinthians"
]

# ==============================
# TEXT INTELLIGENCE
# ==============================

def normalize(text):

    text = unicodedata.normalize(
        "NFKD", str(text or "")
    )

    return "".join(
        char for char in text
        if not unicodedata.combining(char)
    ).lower()


def searchable(text):

    text = normalize(text)
    text = re.sub(r"[^a-z0-9]+", " ", text)

    return " ".join(text.split())


excluded_patterns = [
    re.compile(
        r"\b" + re.escape(searchable(word)) + r"\b"
    )
    for word in excluded_words
]


def valid_article(title, link):

    if not title or not link:
        return False

    if urlsplit(link).scheme not in ("http", "https"):
        return False

    title_text = searchable(title)
    text = searchable(title + " " + link)

    if not re.search(
        r"\b(corinthians|timao|coringao)\b",
        title_text
    ):
        return False

    for pattern in excluded_patterns:

        if pattern.search(text):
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

    if re.search(
        r"\bdurante (?:o )?treinamento do corinthians\b",
        title_text
    ):
        return False

    if re.search(
        r"\b(?:topicos|comentarios|fotos|galeria)\b",
        title_text
    ):
        return False

    if len(title_text.split()) < 5:
        return False

    return True


def clean_link(link):

    parts = urlsplit(link.strip())

    query = urlencode([
        (key, value)
        for key, value in parse_qsl(
            parts.query,
            keep_blank_values=True
        )
        if not key.lower().startswith("utm_")
        and key.lower() not in (
            "fbclid", "gclid", "oc"
        )
    ])

    return urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path.rstrip("/"),
        query,
        ""
    ))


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


# ==============================
# NETWORK
# ==============================

def fetch_page(url, timeout=10, limit=1500000):

    request = urllib.request.Request(
        url,
        headers=HEADERS
    )

    with urllib.request.urlopen(
        request,
        timeout=timeout
    ) as response:

        return (
            response.read(limit),
            response.geturl()
        )


def fetch(url, timeout=15, limit=4000000):

    data, final_url = fetch_page(
        url,
        timeout,
        limit
    )

    return data


def parse_feed(data):

    try:

        return ET.fromstring(data)

    except ET.ParseError:

        text = data.decode(
            "utf-8",
            errors="replace"
        )

        text = re.sub(
            r"[\x00-\x08\x0b\x0c\x0e-\x1f]",
            "",
            text
        )

        text = re.sub(
            r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)",
            "&amp;",
            text
        )

        return ET.fromstring(text)


# ==============================
# GOOGLE NEWS LINK RESOLUTION
# ==============================

def is_google_link(link):

    host = urlsplit(link).netloc.lower()

    return host == "news.google.com"


def is_discovery(article):

    return is_google_link(
        article.get("link", "")
    )


def publisher_domain(source):

    source = searchable(source)

    domains = {
        "meu timao": "meutimao.com.br",
        "lance": "lance.com.br",
        "espn brasil": "espn.com.br",
        "espn": "espn.com.br",
        "r7 esportes": "r7.com",
        "r7": "r7.com",
        "uol": "uol.com.br",
        "uol esporte": "uol.com.br",
        "ge corinthians": "globo.com",
        "ge esportes": "globo.com",
        "gazeta esportiva": "gazetaesportiva.com",
        "infotimao": "infotimao.com.br"
    }

    return domains.get(source, "")


def matches_publisher(url, domain):

    if not domain:
        return False

    parts = urlsplit(url)

    host = (parts.hostname or "").lower()

    if parts.scheme not in ("http", "https"):
        return False

    if not (
        host == domain
        or host.endswith("." + domain)
    ):
        return False

    return len(parts.path.strip("/")) > 3


class PageParser(HTMLParser):

    def __init__(self):

        super().__init__()

        self.images = {}
        self.canonical = ""
        self.links = []

    def handle_starttag(self, tag, attrs):

        attrs = dict(attrs)

        if tag == "meta":

            key = (
                attrs.get("property")
                or attrs.get("name")
                or ""
            ).lower()

            if key in (
                "og:image",
                "og:image:secure_url",
                "twitter:image",
                "twitter:image:src",
                "og:url"
            ):

                self.images[key] = (
                    attrs.get("content", "")
                )

        if tag == "link":

            if attrs.get("rel", "").lower() == "canonical":

                self.canonical = attrs.get(
                    "href", ""
                )

        if tag == "a":

            link = attrs.get("href", "")

            if link:
                self.links.append(link)


def resolve_google_link(link, source):

    if not is_google_link(link):
        return link

    domain = publisher_domain(source)

    if not domain:
        return None

    # Older Google News encoded URLs

    try:

        token = urlsplit(link).path.rstrip("/").split("/")[-1]

        token += "=" * (-len(token) % 4)

        decoded = base64.urlsafe_b64decode(token)

        matches = re.findall(
            rb'https?://[!-~]+',
            decoded
        )

        for match in matches:

            candidate = match.decode(
                "utf-8",
                errors="ignore"
            )

            if matches_publisher(candidate, domain):
                return candidate

    except Exception:
        pass

    # Try normal HTTP redirects and page metadata

    try:

        data, final_url = fetch_page(
            link,
            timeout=8,
            limit=500000
        )

        if matches_publisher(final_url, domain):
            return final_url

        parser = PageParser()

        parser.feed(
            data.decode("utf-8", errors="ignore")
        )

        candidates = [
            parser.canonical,
            parser.images.get("og:url", "")
        ]

        for candidate in candidates:

            candidate = urljoin(
                final_url,
                candidate
            )

            if matches_publisher(candidate, domain):
                return candidate

    except Exception:
        pass

    return None


# ==============================
# IMAGE INTELLIGENCE
# ==============================

def valid_image(url):

    if not isinstance(url, str):
        return False

    if not url.startswith(
        ("https://", "http://")
    ):
        return False

    lower = url.lower()

    blocked = [
        "favicon",
        "placeholder",
        "default-logo",
        "tracking-pixel",
        "gravatar",
        "logo-google",
        "googlelogo",
        "gstatic.com",
        "logo-site",
        "default-image",
        "spacer.gif"
    ]

    return not any(
        word in lower
        for word in blocked
    )


def get_feed_image(article, link):

    for element in article.iter():

        tag = element.tag.split("}")[-1]

        url = urljoin(
            link,
            element.get("url", "")
        )

        media_type = element.get("type", "")
        medium = element.get("medium", "")

        if not valid_image(url):
            continue

        if tag == "thumbnail" and element.get("url"):
            return url

        if tag in ("content", "enclosure"):

            if element.get("url") and (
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

    if is_google_link(link):
        return None

    try:

        data, final_url = fetch_page(
            link,
            timeout=10
        )

        parser = PageParser()

        parser.feed(
            data.decode("utf-8", errors="ignore")
        )

        for key in (
            "og:image:secure_url",
            "og:image",
            "twitter:image",
            "twitter:image:src"
        ):

            image = parser.images.get(key)

            if image:

                image = urljoin(
                    final_url,
                    html.unescape(image)
                )

                if valid_image(image):
                    return image

    except Exception:
        pass

    return None


def enrich_article(article):

    result = dict(article)

    link = result.get("link", "")

    resolved = False
    photo_found = False

    if is_google_link(link):

        direct = resolve_google_link(
            link,
            result.get("source", "")
        )

        if direct:

            if not valid_article(
                result["title"],
                direct
            ):
                return None, False, False

            result["discovery_url"] = link
            result["link"] = direct
            result["publisher_url"] = direct

            link = direct
            resolved = True

    if not valid_image(result.get("image")):

        result["image"] = None

        image = get_page_image(link)

        if image:

            result["image"] = image
            photo_found = True

    return result, resolved, photo_found


# ==============================
# DUPLICATE INTELLIGENCE
# ==============================

stop_words = set("""
a o as os de da do das dos em no na nos nas
e com por para pelo pela um uma uns umas
ao aos que se sobre mais veja saiba detalhes
corinthians timao coringao noticia noticias
""".split())


def title_tokens(title):

    return {
        word for word in searchable(title).split()
        if word not in stop_words
    }


def story_stage(title):

    text = searchable(title)

    stages = {
        "confirmed": (
            "oficializa", "anuncia",
            "assina", "confirmado",
            "acerta", "fecha"
        ),
        "rejected": (
            "rejeita", "nega", "recusa",
            "retira proposta", "desiste",
            "nao chega", "nao chegam"
        ),
        "negotiation": (
            "negocia", "encaminha",
            "consulta", "interesse",
            "proposta", "monitora",
            "conversas", "perto de acordo"
        )
    }

    for stage, words in stages.items():

        for word in words:

            if re.search(
                r"\b" + re.escape(word) + r"\b",
                text
            ):
                return stage

    return None


def story_signature(title):

    text = searchable(title)

    # Specific overlapping transfer reports

    players = (
        "pedro raul",
        "gui negao",
        "alan patrick",
        "yuri alberto",
        "andre luiz",
        "miguel moscardo",
        "willian jose",
        "matheus pereira"
    )

    clubs = (
        "internacional",
        "napoli",
        "zenit",
        "bahia",
        "portuguesa"
    )

    player = next(
        (name for name in players if name in text),
        None
    )

    club = next(
        (name for name in clubs if name in text),
        None
    )

    if not club and re.search(r"\binter\b", text):
        club = "internacional"

    if player and club:

        return (
            player,
            club,
            story_stage(title)
        )

    return None


def same_story(first, second):

    first_title = first.get("title", "")
    second_title = second.get("title", "")

    a = searchable(first_title)
    b = searchable(second_title)

    if a == b:
        return True

    if abs(
        article_date(first)
        - article_date(second)
    ) > 43200:
        return False

    stage_a = story_stage(first_title)
    stage_b = story_stage(second_title)

    # Preserve different stages of developing stories

    if stage_a and stage_b and stage_a != stage_b:
        return False

    similarity = SequenceMatcher(
        None, a, b
    ).ratio()

    if similarity >= 0.88:
        return True

    tokens_a = title_tokens(first_title)
    tokens_b = title_tokens(second_title)

    common = tokens_a & tokens_b
    combined = tokens_a | tokens_b

    if combined and len(common) >= 4:

        overlap = len(common) / len(combined)

        if overlap >= 0.72:
            return True

    signature_a = story_signature(first_title)
    signature_b = story_signature(second_title)

    if (
        signature_a
        and signature_b
        and signature_a == signature_b
        and signature_a[2] is not None
        and len(common) >= 3
    ):
        return True

    return False


def article_quality(article):

    return (
        int(not is_discovery(article)),
        int(valid_image(article.get("image"))),
        article_date(article)
    )


def merge_articles(existing, incoming):

    # Keep the preferred article intact.
    # Do not attach unrelated publisher photographs.

    if article_quality(incoming) > article_quality(existing):

        preferred = dict(incoming)
        alternate = existing

    else:

        preferred = dict(existing)
        alternate = incoming

    if clean_link(
        preferred["link"]
    ) == clean_link(alternate["link"]):

        if not preferred.get("image"):

            preferred["image"] = alternate.get("image")

    related = (
        existing.get("related_sources", [])
        + incoming.get("related_sources", [])
    )

    related.append({
        "source": alternate.get("source", ""),
        "title": alternate.get("title", ""),
        "link": alternate.get("link", ""),
        "published": alternate.get("published", "")
    })

    unique = {}

    for item in related:

        if not item.get("link"):
            continue

        key = clean_link(item["link"])

        if key != clean_link(preferred["link"]):
            unique[key] = item

    preferred["related_sources"] = list(
        unique.values()
    )[:10]

    return preferred


# ==============================
# DATABASE
# ==============================

def load_existing_news():

    if not OUTPUT_FILE.exists():
        return []

    with open(
        OUTPUT_FILE,
        "r",
        encoding="utf-8"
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

successful_feeds = 0
failed_feeds = 0
new_articles = 0
rejected = 0
duplicates = 0
removed_old = 0


def add_article(article):

    global duplicates

    title = article.get("title", "")
    link = article.get("link", "")

    if not valid_article(title, link):
        return "rejected"

    published = article_date(article)

    if published < cutoff:
        return "rejected"

    if published > now.timestamp() + 3600:
        return "rejected"

    for index, old in enumerate(news):

        same_link = (
            clean_link(old["link"])
            == clean_link(link)
        )

        if same_link or same_story(old, article):

            duplicates += 1

            news[index] = merge_articles(
                old,
                article
            )

            return "duplicate"

    news.append(article)

    return "accepted"


# ==============================
# START COLLECTION
# ==============================

print("==============================")
print("TIMAO NEWS - VERSION 1.2")
print("CONTENT INTELLIGENCE")
print("==============================")

existing_news = load_existing_news()

for article in existing_news:

    result = add_article(article)

    if result == "rejected":
        removed_old += 1

print("Previous articles:", len(existing_news))
print("Removed old or unwanted:", removed_old)
print("Retained articles:", len(news))


# ==============================
# RETRIEVE NEWS
# ==============================

for source, url in feeds.items():

    print()
    print("Connecting to:", source)

    try:

        data = fetch(url)

        root = parse_feed(data)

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

            image = get_feed_image(
                article,
                link
            )

            item = {
                "title": title,
                "source": actual_source,
                "language": "Portuguese",
                "published": published,
                "link": link,
                "publisher_url": link,
                "image": image
            }

            result = add_article(item)

            if result == "accepted":

                accepted += 1
                new_articles += 1

                print("NEW:", title)

            elif result == "rejected":

                rejected += 1

        print("Accepted:", accepted)

    except Exception as error:

        failed_feeds += 1

        print("FEED FAILED:", source)
        print("Reason:", error)

    time.sleep(1)


# ==============================
# SORT BY PUBLICATION DATE
# ==============================

news.sort(
    key=article_date,
    reverse=True
)

news = news[:MAX_ARTICLES]


# ==============================
# ARTICLE ENRICHMENT
# ==============================

print()
print("STARTING CONTENT ENRICHMENT")

images_before = sum(
    1 for article in news
    if valid_image(article.get("image"))
)

resolved_links = 0
new_photos = 0

targets = [
    index for index, article in enumerate(news)
    if is_discovery(article)
    or not valid_image(article.get("image"))
][:MAX_IMAGE_REQUESTS]

print("Articles to enrich:", len(targets))

with ThreadPoolExecutor(
    max_workers=MAX_WORKERS
) as executor:

    results = executor.map(
        enrich_article,
        [news[index] for index in targets]
    )

    for index, result in zip(targets, results):

        article, resolved, photo_found = result

        if article is None:

            news[index] = None
            rejected += 1
            continue

        news[index] = article

        if resolved:

            resolved_links += 1

            print(
                "DIRECT LINK FOUND:",
                article["title"]
            )

        if photo_found:

            new_photos += 1

            print(
                "PHOTO FOUND:",
                article["title"]
            )


# ==============================
# FINAL DATABASE CLEANUP
# ==============================

enriched_news = [
    article for article in news
    if article is not None
]

news = []

for article in enriched_news:
    add_article(article)

news.sort(
    key=article_date,
    reverse=True
)

news = news[:MAX_ARTICLES]


# ==============================
# SAFELY SAVE DATABASE
# ==============================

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


# ==============================
# PERFORMANCE REPORT
# ==============================

images_found = sum(
    1 for article in news
    if valid_image(article.get("image"))
)

direct_links = sum(
    1 for article in news
    if not is_discovery(article)
)

coverage = round(
    images_found / len(news) * 100,
    1
) if news else 0

sources = Counter(
    article.get("source", "Unknown")
    for article in news
)

print()
print("==============================")
print("COLLECTION COMPLETE")
print("==============================")

print("Feed endpoints:", len(feeds))
print("Successful feeds:", successful_feeds)
print("Failed feeds:", failed_feeds)
print("New articles:", new_articles)
print("Duplicates:", duplicates)
print("Rejected:", rejected)
print("Removed old or unwanted:", removed_old)
print("Total articles:", len(news))

print()
print("IMAGE INTELLIGENCE")
print("Images before enrichment:", images_before)
print("New photos found:", new_photos)
print("Total images:", images_found)
print("Image coverage:", str(coverage) + "%")

print()
print("LINK INTELLIGENCE")
print("New direct links resolved:", resolved_links)
print("Total direct links:", direct_links)
print("Remaining discovery links:", len(news) - direct_links)

print()
print("PUBLISHER BREAKDOWN")

for source, count in sources.most_common():

    print(source + ":", count)

print("==============================")
print("VAI CORINTHIANS!")

