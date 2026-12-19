
# Timao News - Content Intelligence v1.3

import urllib.request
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
MAX_WORKERS = 4
MAX_ENRICHMENT = 100
RETRY_HOURS = 6

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.5"
}

feeds = {
    "GE Corinthians":
        "https://pox.globo.com/rss/ge/futebol/times/corinthians/",
    "GE Esportes":
        "https://pox.globo.com/rss/ge/",
    "Gazeta Esportiva":
        "https://www.gazetaesportiva.com/feed/",
    "UOL Corinthians":
        "https://rss.esporte.uol.com.br/futebol/clubes/corinthians.xml",
    "UOL Futebol":
        "https://esporte.uol.com.br/futebol/ultimas/index.xml",
    "InfoTimao":
        "https://www.infotimao.com.br/blog-feed.xml"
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

NOW = datetime.now(timezone.utc)

CUTOFF = (
    NOW - timedelta(days=RETENTION_DAYS)
).timestamp()

stats = Counter()

# ==============================
# TEXT INTELLIGENCE
# ==============================

def normalize(text):

    text = unicodedata.normalize(
        "NFKD", str(text or "")
    )

    return "".join(
        c for c in text
        if not unicodedata.combining(c)
    ).lower()


def searchable(text):

    return " ".join(
        re.sub(
            r"[^a-z0-9]+",
            " ",
            normalize(text)
        ).split()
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
    "goleira",
    "zagueira",
    "zagueiras",
    "atacante emprestada",
    "atacante contratada",
    "jogadora",
    "jogadoras",
    "artilheira",
    "lateral esquerda contratada",
    "vic albuquerque",
    "gabi zanotti",
    "tamires",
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
    "surfe",
    "surf",
    "surfista",
    "gabriel medina",
    "antropova",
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
    "forum",
    "enquete",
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
    "ultimas do corinthians",
    "raio x do mercado",
    "achados e perdidos"
]

excluded_patterns = [
    re.compile(
        r"\b" + re.escape(searchable(word)) + r"\b"
    )
    for word in excluded_words
]


def valid_article(title, link):

    if not title or not link:
        return False

    parts = urlsplit(link)

    if parts.scheme not in ("http", "https"):
        return False

    if not parts.hostname:
        return False

    title_text = searchable(title)

    text = searchable(
        title + " " + parts.path
    )

    if not re.search(
        r"\b(corinthians|timao|coringao)\b",
        title_text
    ):
        return False

    if any(
        pattern.search(text)
        for pattern in excluded_patterns
    ):
        return False

    if re.search(
        r"\b(?:sub|under|u)\s*\d{1,2}\b",
        text
    ):
        return False

    if re.search(
        r"\bex\s+\w+(?:\s+\w+){0,2}\s+do corinthians\b",
        title_text
    ):
        return False

    if re.search(
        r"\b(?:topicos|comentarios|galeria)\b",
        title_text
    ):
        return False

    if re.search(
        r"\btorcedor do corinthians\b",
        title_text
    ) and re.search(
        r"\b(?:campeao mundial|tetracampeao|medalha)\b",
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


def timestamp(value):

    try:
        date = parsedate_to_datetime(value)

    except Exception:

        try:
            date = datetime.fromisoformat(
                str(value).replace("Z", "+00:00")
            )

        except Exception:
            return 0

    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)

    return date.timestamp()


def article_date(article):

    return timestamp(
        article.get("published", "")
    )


# ==============================
# NETWORK INTELLIGENCE
# ==============================

def fetch_page(
    url,
    timeout=10,
    limit=2000000,
    data=None,
    extra_headers=None
):

    headers = dict(HEADERS)

    if extra_headers:
        headers.update(extra_headers)

    request = urllib.request.Request(
        url,
        data=data,
        headers=headers
    )

    with urllib.request.urlopen(
        request,
        timeout=timeout
    ) as response:

        return (
            response.read(limit),
            response.geturl()
        )


def fetch(url):

    data, _ = fetch_page(
        url,
        timeout=15,
        limit=8000000
    )

    return data


def parse_feed(data):

    try:

        root = ET.fromstring(data)

        if root.tag.split("}")[-1] != "rss":
            raise ValueError("Not an RSS feed")

        return root.findall(".//item"), False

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

        # Preserve CDATA while repairing entities.

        sections = re.split(
            r"(<!\[CDATA\[.*?\]\]>)",
            text,
            flags=re.DOTALL
        )

        for index in range(0, len(sections), 2):

            sections[index] = re.sub(
                r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)",
                "&amp;",
                sections[index]
            )

        repaired = "".join(sections)

        try:

            root = ET.fromstring(repaired)

            return root.findall(".//item"), True

        except ET.ParseError:

            # Recover individual valid RSS items.

            items = []

            namespaces = " ".join(
                dict.fromkeys(
                    re.findall(
                        r'xmlns(?::[\w.-]+)?\s*=\s*["\'][^"\']+["\']',
                        repaired
                    )
                )
            )

            blocks = re.findall(
                r"<item\b[^>]*>.*?</item\s*>",
                repaired,
                flags=re.DOTALL | re.IGNORECASE
            )

            for block in blocks:

                try:

                    wrapped = (
                        f"<root {namespaces}>"
                        + block
                        + "</root>"
                    )

                    root = ET.fromstring(wrapped)

                    items.extend(list(root))

                except ET.ParseError:
                    continue

            if not items:
                raise ValueError(
                    "RSS repair unsuccessful"
                )

            return items, True


# ==============================
# PUBLISHER INTELLIGENCE
# ==============================

def is_google_link(link):

    return (
        urlsplit(link).hostname
        == "news.google.com"
    )


def is_discovery(article):

    return is_google_link(
        article.get("link", "")
    )


def publisher_domain(source):

    domains = {
        "meu timao": "meutimao.com.br",
        "lance": "lance.com.br",
        "espn brasil": "espn.com.br",
        "espn": "espn.com.br",
        "r7 esportes": "r7.com",
        "r7": "r7.com",
        "uol": "uol.com.br",
        "uol esporte": "uol.com.br",
        "folha de s paulo": "uol.com.br",
        "ge corinthians": "globo.com",
        "ge esportes": "globo.com",
        "ge": "globo.com",
        "gazeta esportiva": "gazetaesportiva.com",
        "infotimao": "infotimao.com.br"
    }

    return domains.get(
        searchable(source),
        ""
    )


def matches_publisher(url, domain):

    if not url or not domain:
        return False

    parts = urlsplit(url)

    host = (parts.hostname or "").lower()

    return (
        parts.scheme in ("http", "https")
        and (
            host == domain
            or host.endswith("." + domain)
        )
        and len(parts.path.strip("/")) > 3
    )


class PageParser(HTMLParser):

    def __init__(self):

        super().__init__()

        self.images = {}
        self.canonical = ""
        self.signature = ""
        self.timestamp = ""
        self.title = ""

    def handle_starttag(self, tag, attrs):

        attrs = dict(attrs)

        if attrs.get("data-n-a-sg"):

            self.signature = attrs.get(
                "data-n-a-sg", ""
            )

        if attrs.get("data-n-a-ts"):

            self.timestamp = attrs.get(
                "data-n-a-ts", ""
            )

        if tag == "meta":

            key = (
                attrs.get("property")
                or attrs.get("name")
                or ""
            ).lower()

            self.images[key] = attrs.get(
                "content", ""
            )

            if key == "og:title":

                self.title = attrs.get(
                    "content", ""
                )

        if tag == "link":

            if "canonical" in attrs.get(
                "rel", ""
            ).lower().split():

                self.canonical = attrs.get(
                    "href", ""
                )


# ==============================
# GOOGLE NEWS DECODER
# ==============================

def resolve_google_link(link, source):

    if not is_google_link(link):
        return link, "already_direct"

    domain = publisher_domain(source)

    if not domain:
        return None, "unknown_publisher"

    token = urlsplit(
        link
    ).path.rstrip("/").split("/")[-1]

    if not re.fullmatch(
        r"[A-Za-z0-9_-]+",
        token
    ):
        return None, "invalid_token"

    # Method 1: Legacy encoded publisher URLs.

    try:

        decoded = base64.urlsafe_b64decode(
            token + "=" * (-len(token) % 4)
        )

        candidates = re.findall(
            rb'https?://[!-~]+',
            decoded
        )

        for candidate in candidates:

            candidate = candidate.decode(
                "utf-8",
                errors="ignore"
            )

            if matches_publisher(
                candidate, domain
            ):
                return candidate, "legacy"

    except Exception:
        pass

    # Method 2: Google News article metadata.

    signature = ""
    article_timestamp = ""
    last_error = "metadata_unavailable"

    for route in ("articles", "rss/articles"):

        try:

            url = (
                "https://news.google.com/"
                + route
                + "/"
                + token
                + "?hl=pt-BR&gl=BR&ceid=BR:pt-419"
            )

            data, final_url = fetch_page(
                url,
                timeout=8
            )

            if matches_publisher(
                final_url, domain
            ):
                return final_url, "redirect"

            parser = PageParser()

            parser.feed(
                data.decode(
                    "utf-8",
                    errors="ignore"
                )
            )

            for candidate in (
                parser.canonical,
                parser.images.get("og:url", "")
            ):

                if not candidate:
                    continue

                candidate = urljoin(
                    final_url,
                    candidate
                )

                if matches_publisher(
                    candidate, domain
                ):
                    return candidate, "metadata"

            signature = parser.signature
            article_timestamp = parser.timestamp

            if signature and article_timestamp:
                break

        except Exception as error:

            last_error = (
                "metadata_"
                + type(error).__name__
            )

    if not signature or not article_timestamp:

        return None, last_error

    # Method 3: Modern Google News decoding.
    # This endpoint is unofficial and may change.

    try:

        context = [
            [
                "pt-BR",
                "BR",
                ["FINANCE_TOP_INDICES", "WEB_TEST_1_0_0"],
                None,
                None,
                1,
                1,
                "BR:pt-419",
                None,
                180,
                None,
                None,
                None,
                None,
                None,
                0,
                None,
                None,
                [1608992183, 723341000]
            ],
            "pt-BR",
            "BR",
            1,
            [2, 3, 4, 8],
            1,
            0,
            "655000234",
            0,
            0,
            None,
            0
        ]

        payload = [
            "garturlreq",
            context,
            token,
            int(article_timestamp),
            signature
        ]

        rpc = [[[
            "Fbv4je",
            json.dumps(
                payload,
                separators=(",", ":")
            ),
            None,
            "generic"
        ]]]

        body = urlencode({
            "f.req": json.dumps(rpc)
        }).encode("utf-8")

        data, _ = fetch_page(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute?rpcids=Fbv4je",
            timeout=12,
            data=body,
            extra_headers={
                "Content-Type":
                    "application/x-www-form-urlencoded;charset=UTF-8",
                "Referer":
                    "https://news.google.com/",
                "Origin":
                    "https://news.google.com"
            }
        )

        response = data.decode(
            "utf-8",
            errors="replace"
        )

        def inspect(value):

            if isinstance(value, list):

                if (
                    len(value) > 1
                    and value[0] == "garturlres"
                    and isinstance(value[1], str)
                ):

                    if matches_publisher(
                        value[1], domain
                    ):
                        return value[1]

                for child in value:

                    found = inspect(child)

                    if found:
                        return found

            elif isinstance(value, str):

                if value.startswith(("[", "{")):

                    try:
                        return inspect(
                            json.loads(value)
                        )
                    except Exception:
                        pass

            elif isinstance(value, dict):

                for child in value.values():

                    found = inspect(child)

                    if found:
                        return found

            return None

        for line in response.splitlines():

            line = line.strip()

            if not line.startswith("["):
                continue

            try:

                candidate = inspect(
                    json.loads(line)
                )

                if candidate:
                    return candidate, "modern"

            except Exception:
                continue

        return None, "decoder_no_publisher_url"

    except Exception as error:

        return (
            None,
            "decoder_" + type(error).__name__
        )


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

    blocked = (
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
    )

    return not any(
        word in url.lower()
        for word in blocked
    )


def get_feed_image(article, link):

    for element in article.iter():

        tag = element.tag.split("}")[-1]

        raw_url = element.get("url", "")

        if not raw_url:
            continue

        url = urljoin(link, raw_url)

        if not valid_image(url):
            continue

        media_type = element.get("type", "")
        medium = element.get("medium", "")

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
            "description",
            "encoded",
            "content"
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
        return None, "unresolved_link"

    try:

        data, final_url = fetch_page(
            link,
            timeout=10
        )

        parser = PageParser()

        parser.feed(
            data.decode(
                "utf-8",
                errors="ignore"
            )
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
                    return image, "photo_found"

        return None, "no_image_metadata"

    except Exception as error:

        return (
            None,
            "image_" + type(error).__name__
        )


def enrich_article(article):

    result = dict(article)

    link = result.get("link", "")

    resolved = False
    photo_found = False
    diagnostics = []

    if is_google_link(link):

        direct, method = resolve_google_link(
            link,
            result.get("source", "")
        )

        diagnostics.append(method)

        if direct:

            if not valid_article(
                result["title"],
                direct
            ):

                return (
                    None,
                    False,
                    False,
                    ["rejected_after_resolution"]
                )

            result["discovery_url"] = link
            result["link"] = direct
            result["publisher_url"] = direct

            link = direct
            resolved = True

    if not valid_image(result.get("image")):

        result["image"] = None

        if not is_google_link(link):

            image, status = get_page_image(link)

            diagnostics.append(status)

            if image:

                result["image"] = image
                photo_found = True

    result["last_enrichment_attempt"] = (
        datetime.now(timezone.utc).isoformat()
    )

    result["enrichment_status"] = diagnostics

    return (
        result,
        resolved,
        photo_found,
        diagnostics
    )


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

    text = searchable(title)

    replacements = {
        "vitor pereira": "vitorpereira",
        "comissao tecnica": "comissao",
        "auxiliares": "comissao",
        "inter": "internacional",
        "quita": "paga",
        "quitou": "paga",
        "pagou": "paga",
        "reprovou": "rejeita",
        "reprova": "rejeita",
        "derrubou": "derruba",
        "suspende": "derruba"
    }

    for old, new in replacements.items():

        text = re.sub(
            r"\b" + re.escape(old) + r"\b",
            new,
            text
        )

    return {
        word for word in text.split()
        if word not in stop_words
    }


def story_stage(title):

    text = searchable(title)

    stages = {
        "rejected": (
            "rejeita", "nega", "recusa",
            "retira proposta", "desiste",
            "nao chega", "nao chegam"
        ),
        "confirmed": (
            "oficializa", "anuncia",
            "assina", "confirmado",
            "acerta", "fecha"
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

    # Conservative event-specific grouping.

    if (
        re.search(r"\b(paga|quita|pagou|quitou)\b", text)
        and "vitor pereira" in text
        and re.search(
            r"\b(divida|comissao|auxiliares|transfer)\b",
            text
        )
    ):
        return "vitor_pereira_payment"

    if (
        "yuri alberto" in text
        and "liminar" in text
        and re.search(
            r"\b(derruba|suspende|consegue)\b",
            text
        )
        and not re.search(
            r"\b(pede|tenta|recorre|pode)\b",
            text
        )
    ):
        return "yuri_contract_court_decision"

    if (
        "orcamento" in text
        and "2027" in text
        and re.search(
            r"\b(rejeita|reprova|reprovou|rejeitou)\b",
            text
        )
    ):
        return "budget_rejected_2027"

    if (
        "bidu" in text
        and re.search(
            r"\b(cirurgia|cirurgico)\b",
            text
        )
        and not re.search(
            r"\b(recuperacao|retorno|volta)\b",
            text
        )
    ):
        return "bidu_surgery"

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

    if stage_a and stage_b and stage_a != stage_b:
        return False

    if SequenceMatcher(
        None, a, b
    ).ratio() >= 0.88:
        return True

    tokens_a = title_tokens(first_title)
    tokens_b = title_tokens(second_title)

    common = tokens_a & tokens_b
    combined = tokens_a | tokens_b

    if (
        combined
        and len(common) >= 4
        and len(common) / len(combined) >= 0.72
    ):
        return True

    signature_a = story_signature(first_title)
    signature_b = story_signature(second_title)

    if (
        signature_a
        and signature_a == signature_b
    ):
        return True

    return False


def article_quality(article):

    # Publication date comes first.
    # Photos must not artificially promote older news.

    return (
        article_date(article),
        int(not is_discovery(article)),
        int(valid_image(article.get("image")))
    )


def article_links(article):

    return {
        clean_link(article[key])
        for key in ("link", "discovery_url")
        if article.get(key)
    }


def merge_articles(existing, incoming):

    same_url = bool(
        article_links(existing)
        & article_links(incoming)
    )

    if same_url:

        # Preserve a previously resolved direct URL.

        def same_article_quality(item):

            return (
                int(not is_discovery(item)),
                int(valid_image(item.get("image"))),
                article_date(item)
            )

        incoming_wins = (
            same_article_quality(incoming)
            > same_article_quality(existing)
        )

    else:

        incoming_wins = (
            article_quality(incoming)
            > article_quality(existing)
        )

    if incoming_wins:

        preferred = dict(incoming)
        alternate = existing

    else:

        preferred = dict(existing)
        alternate = incoming

    if same_url:

        if not preferred.get("image"):

            preferred["image"] = alternate.get(
                "image"
            )

        if not preferred.get("discovery_url"):

            preferred["discovery_url"] = (
                alternate.get("discovery_url")
            )

        attempts = [
            existing.get(
                "last_enrichment_attempt", ""
            ),
            incoming.get(
                "last_enrichment_attempt", ""
            )
        ]

        preferred["last_enrichment_attempt"] = max(
            attempts,
            key=timestamp
        )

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

        link = item.get("link", "")

        if not link:
            continue

        key = clean_link(link)

        if key not in article_links(preferred):

            if valid_article(
                item.get("title", ""),
                link
            ):

                unique[key] = item

    preferred["related_sources"] = list(
        unique.values()
    )[:10]

    return preferred


# ==============================
# DATABASE INTELLIGENCE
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


news = []


def add_article(article):

    title = article.get("title", "")
    link = article.get("link", "")

    if not valid_article(title, link):
        return "rejected"

    published = article_date(article)

    if published < CUTOFF:
        return "rejected"

    if published > NOW.timestamp() + 3600:
        return "rejected"

    links = article_links(article)

    for index, old in enumerate(news):

        if (
            links & article_links(old)
            or same_story(old, article)
        ):

            stats["duplicates"] += 1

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
print("TIMAO NEWS - VERSION 1.3")
print("CONTENT INTELLIGENCE")
print("==============================")

existing_news = load_existing_news()

for article in existing_news:

    result = add_article(article)

    if result == "rejected":

        stats["removed"] += 1

        print(
            "REMOVED:",
            article.get("title", "")
        )

print("Previous articles:", len(existing_news))
print("Removed old or unwanted:", stats["removed"])
print("Retained articles:", len(news))


# ==============================
# RETRIEVE NEWS
# ==============================

for source, url in feeds.items():

    print()
    print("Connecting to:", source)

    try:

        data = fetch(url)

        articles, repaired = parse_feed(data)

        stats["successful_feeds"] += 1

        if repaired:

            stats["repaired_feeds"] += 1

            print("RSS REPAIR SUCCESSFUL")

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
                    or source.replace(
                        " Discovery", ""
                    )
                )

                suffix = " - " + publisher

                if (
                    publisher
                    and title.endswith(suffix)
                ):

                    title = title[:-len(suffix)]

            if not valid_article(title, link):

                stats["rejected"] += 1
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
                stats["new_articles"] += 1

                print("NEW:", title)

            elif result == "rejected":

                stats["rejected"] += 1

        print("Accepted:", accepted)

    except Exception as error:

        stats["failed_feeds"] += 1

        print("FEED FAILED:", source)
        print("Reason:", error)

    time.sleep(1)


# ==============================
# ARTICLE ENRICHMENT
# ==============================

news.sort(
    key=article_date,
    reverse=True
)

# Keep extra candidates in case enrichment
# removes unwanted articles or duplicates.

news = news[:MAX_ARTICLES + 30]

images_before = sum(
    1 for article in news[:MAX_ARTICLES]
    if valid_image(article.get("image"))
)

print()
print("STARTING CONTENT ENRICHMENT")

targets = []

for index, article in enumerate(
    news[:MAX_ARTICLES]
):

    needs_enrichment = (
        is_discovery(article)
        or not valid_image(
            article.get("image")
        )
    )

    if not needs_enrichment:
        continue

    last_attempt = timestamp(
        article.get(
            "last_enrichment_attempt", ""
        )
    )

    if (
        NOW.timestamp() - last_attempt
        < RETRY_HOURS * 3600
    ):

        stats["retry_skipped"] += 1
        continue

    targets.append(index)

targets = targets[:MAX_ENRICHMENT]

print("Articles to enrich:", len(targets))

diagnostics = Counter()

with ThreadPoolExecutor(
    max_workers=MAX_WORKERS
) as executor:

    results = executor.map(
        enrich_article,
        [news[index] for index in targets]
    )

    for index, result in zip(targets, results):

        article, resolved, photo_found, messages = result

        diagnostics.update(messages)

        if article is None:

            news[index] = None
            stats["rejected"] += 1
            continue

        news[index] = article

        if resolved:

            stats["resolved_links"] += 1

            print(
                "DIRECT LINK FOUND:",
                article["title"]
            )

        if photo_found:

            stats["new_photos"] += 1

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

if stats["successful_feeds"] > 0 and news:

    temporary_file = OUTPUT_FILE.with_suffix(
        ".tmp"
    )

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
print("Successful feeds:", stats["successful_feeds"])
print("Failed feeds:", stats["failed_feeds"])
print("Repaired feeds:", stats["repaired_feeds"])
print("New articles:", stats["new_articles"])
print("Duplicates:", stats["duplicates"])
print("Rejected:", stats["rejected"])
print("Removed old or unwanted:", stats["removed"])
print("Total articles:", len(news))

print()
print("IMAGE INTELLIGENCE")
print("Images before enrichment:", images_before)
print("New photos found:", stats["new_photos"])
print("Total images:", images_found)
print("Image coverage:", str(coverage) + "%")

print()
print("LINK INTELLIGENCE")
print("New direct links resolved:", stats["resolved_links"])
print("Total direct links:", direct_links)
print("Remaining discovery links:", len(news) - direct_links)
print("Retries postponed:", stats["retry_skipped"])

print()
print("ENRICHMENT DIAGNOSTICS")

for reason, count in diagnostics.most_common():

    print(reason + ":", count)

print()
print("PUBLISHER BREAKDOWN")

for source, count in sources.most_common():

    print(source + ":", count)

print("==============================")
print("VAI CORINTHIANS!")
