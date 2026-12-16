# Timao News - Version 0.6

import urllib.request
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
import time
import json
from pathlib import Path
from email.utils import parsedate_to_datetime

# NEWS SEARCH SETTINGS

searches = {
    "Portuguese": {
        "query": 'Corinthians (futebol OR Timao OR Timão) -feminino -basquete -futsal -sub-20 -sub-17 -Copinha when:1d',
        "region": "hl=pt-BR&gl=BR&ceid=BR:pt-419"
    },
    "English": {
        "query": 'Corinthians Brazil football -women -basketball -futsal -youth -Corinthian-Casuals when:1d',
        "region": "hl=en-US&gl=US&ceid=US:en"
    }
}

# EXCLUDED NEWS TOPICS

excluded_words = [
    "feminino",
    "feminina",
    "women",
    "womens",
    "basquete",
    "basketball",
    "futsal",
    "sub-20",
    "sub-17",
    "sub-15",
    "copinha",
    "corinthian-casuals",
    "corinthians casuals"
]

# NEWS STORAGE

all_news = []
seen_titles = set()

# STARTUP MESSAGE

print("========================================")
print("TIMAO NEWS - VERSION 0.6")
print("Sport Club Corinthians Paulista")
print("Men's professional football")
print("========================================")

# RETRIEVE NEWS

for language, settings in searches.items():

    query = urllib.parse.quote(settings["query"])

    url = (
        "https://news.google.com/rss/search?q="
        + query
        + "&"
        + settings["region"]
    )

    print("Connecting to", language, "news feed...")

    time.sleep(5)

    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            data = response.read()

    except urllib.error.HTTPError as error:
        print("Connection failed:", error.code)

        if error.code == 429:
            print("Rate limit reached. Try again later.")
            break

        continue

    except urllib.error.URLError as error:
        print("Network error:", error.reason)
        continue

    root = ET.fromstring(data)
    articles = root.findall("./channel/item")

    # FILTER ARTICLES

    for article in articles:

        title = article.findtext("title", "")
        normalized_title = title.lower().strip()

        if "corinthians" not in normalized_title:
            continue

        if any(word in normalized_title for word in excluded_words):
            continue

        if normalized_title in seen_titles:
            continue

        seen_titles.add(normalized_title)

        news = {
            "title": title,
            "source": article.findtext("source"),
            "link": article.findtext("link"),
            "date": article.findtext("pubDate"),
            "language": language
        }

        all_news.append(news)

# SORT NEWS FROM NEWEST TO OLDEST

all_news.sort(
    key=lambda news: parsedate_to_datetime(news["date"]),
    reverse=True
)

# DISPLAY NEWS IN TERMINAL

print("----------------------------------------")
print("Total filtered articles:", len(all_news))
print("----------------------------------------")

for news in all_news[:20]:

    print("Headline:", news["title"])
    print("Source:", news["source"])
    print("Language:", news["language"])
    print("Published:", news["date"])
    print("Link:", news["link"])
    print("----------------------------------------")

# SAVE NEWS TO JSON FILE

file_path = Path(__file__).with_name("news.json")

if all_news:

    with open(file_path, "w", encoding="utf-8") as file:
        json.dump(
            all_news,
            file,
            ensure_ascii=False,
            indent=4
        )

    print("JSON file created successfully!")
    print("Articles saved:", len(all_news))
    print("File location:", file_path)

else:
    print("No news retrieved. Existing file preserved.")

# COMPLETION MESSAGE

print("========================================")
print("News retrieval complete!")
print("Vai Corinthians!")
print("========================================")