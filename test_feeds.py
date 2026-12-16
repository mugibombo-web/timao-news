# Timao News - Direct Feed Collector v0.9

import urllib.request
import xml.etree.ElementTree as ET
import json
import time
import re
import unicodedata

from pathlib import Path
from email.utils import parsedate_to_datetime

BASE = Path(__file__).resolve().parent
OUTPUT_FILE = BASE / "direct_news.json"

feeds = {
    "GE Esportes": "https://pox.globo.com/rss/ge/",
    "Gazeta Esportiva": "https://www.gazetaesportiva.com/feed/"
}

# Unwanted news categories

excluded_words = [
    "copinha",
    "copa sao paulo",
    "categorias de base",
    "categoria de base",
    "futebol de base",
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
    "handebol"
]


# Normalize text for easier filtering

def normalize(text):

    text = unicodedata.normalize("NFKD", text)

    text = "".join(
        char for char in text
        if not unicodedata.combining(char)
    )

    return text.lower()


# Check if article belongs to the men's team

def valid_article(title, link):

    text = normalize(title + " " + link)

    if "corinthians" not in text:
        return False

    for word in excluded_words:

        if re.search(
            r"\b" + re.escape(word) + r"\b", text
        ):
            return False

    # Exclude youth age groups

    if re.search(
        r"\b(?:sub|under|u)[\s_-]*\d{1,2}\b",
        text
    ):
        return False

    return True


# Find article image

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


# Sort articles by publication date

def article_date(article):

    try:
        return parsedate_to_datetime(
            article["published"]
        ).timestamp()

    except Exception:
        return 0


# Start news collection

news = []
seen_links = set()
rejected = 0

print("==============================")
print("TIMAO NEWS - VERSION 0.9")
print("MEN'S PROFESSIONAL FOOTBALL")
print("==============================")

for source, url in feeds.items():

    print()
    print("Connecting to:", source)

    try:

        request = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0"}
        )

        with urllib.request.urlopen(
            request, timeout=20
        ) as response:

            data = response.read()

        root = ET.fromstring(data)

        articles = root.findall(".//item")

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

            if not link or link in seen_links:
                continue

            seen_links.add(link)

            image = get_image(article)

            news.append({
                "title": title,
                "source": source,
                "language": "Portuguese",
                "published": published,
                "link": link,
                "publisher_url": link,
                "image": image
            })

            accepted += 1

            print()
            print("Headline:", title)
            print("Source:", source)
            print("Link:", link)

            if image:
                print("IMAGE FOUND!")
                print(image)
            else:
                print("No image available.")

        print()
        print("Accepted articles:", accepted)

    except Exception as error:

        print("CONNECTION FAILED:", error)

    time.sleep(3)


# Sort newest articles first

news.sort(key=article_date, reverse=True)


# Save separate database

if news:

    with open(
        OUTPUT_FILE, "w", encoding="utf-8"
    ) as file:

        json.dump(
            news,
            file,
            ensure_ascii=False,
            indent=4
        )

    print("Saved to:", OUTPUT_FILE.name)

else:

    print("No matching news. Existing file preserved.")


images_found = sum(
    1 for article in news if article["image"]
)

print()
print("==============================")
print("COLLECTION COMPLETE")
print("Articles accepted:", len(news))
print("Articles rejected:", rejected)
print("Images found:", images_found)
print("==============================")
print("VAI CORINTHIANS!")
