"""Read public feeds on demand. Returned text is display data, never a tool instruction."""
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree


@dataclass(frozen=True)
class Hit:
    title: str
    source: str
    url: str
    summary: str
    date: str


def clean(text):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", text or "")).split())


def fetch(url):
    request = Request(url, headers={"User-Agent": "JarvisDesktop/1.0 (personal feed reader)"})
    with urlopen(request, timeout=6) as response:
        return response.read(1_000_000)


def search(query, news):
    if news:
        google = "https://news.google.com/rss"
        feeds = [google + "/search?" + urlencode({"q": query + " when:2d", "hl":"en-IN",
                 "gl":"IN", "ceid":"IN:en"})] if query else [
                 "https://feeds.bbci.co.uk/news/world/rss.xml", google + "?hl=en-IN&gl=IN&ceid=IN:en"]
    else:
        feeds = ["https://www.bing.com/search?" + urlencode({"format":"rss","q":query})]
    now = datetime.now(timezone.utc)
    for url in feeds:
        hits = []
        seen = set()
        try:
            root = ElementTree.fromstring(fetch(url))
            for item in root.findall(".//item"):
                link = (item.findtext("link") or "").strip()
                parsed = urlsplit(link)
                if parsed.scheme not in {"https", "http"} or not parsed.hostname or link in seen:
                    continue
                date = ""
                if news:
                    try:
                        stamp = parsedate_to_datetime(item.findtext("pubDate") or "")
                        if not now - timedelta(hours=48) <= stamp <= now + timedelta(minutes=10):
                            continue
                        date = stamp.astimezone().strftime("%d %b")
                    except (ValueError, TypeError, OverflowError):
                        continue
                title = clean(item.findtext("title"))[:220]
                source = clean(item.findtext("source")) or (
                    "BBC News" if "bbci.co.uk" in url else parsed.hostname.removeprefix("www."))
                title = title.removesuffix(" - " + source)
                if not title:
                    continue
                summary = clean(item.findtext("description"))[:260]
                if "news.google.com" in url or summary == title:
                    summary = ""
                hits.append(Hit(title, source, link, summary, date))
                seen.add(link)
                if len(hits) == 3:
                    break
        except (OSError, ValueError, ElementTree.ParseError):
            continue
        if hits:
            return hits
    return []


def intent(text):
    normalized = text.lower().strip(" .?!")
    explicit = re.fullmatch(r"(?:search (?:the )?web(?: for)?|web search|look up|search(?: for)?) (.+)", normalized)
    topic = explicit[1] if explicit else normalized
    if not explicit and not re.match(r"^(?:(?:what(?:'s| is| are)|give me|tell me|show me|search(?: for)?) (?:the |some )?)?(?:today's |current |latest |top |world |breaking )*(?:news|headlines)\b", topic):
        if re.match(r"(?:what|give|show|tell|any|latest|current)\b", topic) and re.search(r"\b(news|headlines)\b", topic):
            query = re.sub(r"\b(what|s|is|are|the|give|show|me|tell|any|latest|current|headlines|news|today|about|on|in)\b", " ", topic)
            return " ".join(query.replace("'", " ").split()), True
        if re.match(r"(?:(?:current|latest|today.s) )?(?:weather|price|score)s?\b",topic):
            return topic, False
        if re.match(r"(?:what(?:'s| is)|who is|how much is)\b", topic) and not re.search(r"\b(my|your|you|jarvis)\b", topic):
            return topic, False
        return None
    if re.search(r"\b(news|headlines)\b", topic):
        cleaned = re.sub(r"^(?:what(?:'s| is| are)|give me|tell me|show me|search(?: for)?)\s+", "", topic)
        cleaned = re.sub(r"\b(the|some|today's|today|current|latest|top|world|breaking|news|headlines|about|on|in|for)\b", " ", cleaned)
        return " ".join(cleaned.split()), True
    return topic, False
