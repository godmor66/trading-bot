import feedparser
import requests
from datetime import datetime, timedelta
import pytz
import logging
import time
from email.utils import parsedate_to_datetime
from deep_translator import GoogleTranslator
from config import MARKETS, NEWS_FEEDS, COLOMBIA_TZ

logger = logging.getLogger(__name__)

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept': 'application/rss+xml, application/xml, text/xml, */*',
}

# Cache de traducciones para no repetir llamadas
_translation_cache: dict = {}

# Palabras clave para commodities (en inglés para buscar en noticias en inglés)
COMMODITY_KEYWORDS = {
    'gold': ['gold', 'xau', 'oro', 'bullion', 'precious metal', 'metal precioso'],
    'silver': ['silver', 'xag', 'plata', 'precious metal', 'metal precioso'],
    'oil_wti': ['wti', 'crude oil', 'petróleo', 'petroleo', 'oil price', 'barrel', 'brent', 'opec', 'nymex'],
    'oil_brent': ['brent', 'crude oil', 'petróleo', 'petroleo', 'oil price', 'barrel', 'opec', 'ice'],
}


def translate_text(text: str) -> str:
    """Traduce texto al español con caché para evitar llamadas repetidas"""
    if not text or not text.strip():
        return text
    # Revisar cache
    if text in _translation_cache:
        return _translation_cache[text]
    # Si el texto ya parece español no traducir
    spanish_indicators = ['el ', 'la ', 'los ', 'las ', 'del ', 'de ', 'en ', 'por ', 'con ', 'que ']
    text_lower = text.lower()
    spanish_count = sum(1 for w in spanish_indicators if w in text_lower)
    if spanish_count >= 3:
        _translation_cache[text] = text
        return text
    try:
        translated = GoogleTranslator(source='auto', target='es').translate(text[:500])
        if translated:
            _translation_cache[text] = translated
            return translated
    except Exception as e:
        logger.debug(f"Translation error: {e}")
    _translation_cache[text] = text
    return text


def translate_news_batch(news_list: list) -> list:
    """Traduce una lista de noticias al español"""
    translated = []
    for item in news_list:
        new_item = item.copy()
        try:
            new_item['title_es'] = translate_text(item.get('title', ''))
            summary = item.get('summary', '')
            if summary:
                new_item['summary_es'] = translate_text(summary[:300])
            else:
                new_item['summary_es'] = ''
            # Pequeña pausa para no saturar la API de Google
            time.sleep(0.15)
        except Exception:
            new_item['title_es'] = item.get('title', '')
            new_item['summary_es'] = item.get('summary', '')
        translated.append(new_item)
    return translated


def parse_entry_date(entry) -> datetime:
    """Parsea la fecha de una entrada RSS"""
    try:
        if hasattr(entry, 'published'):
            try:
                dt = parsedate_to_datetime(entry.published)
                return dt.astimezone(pytz.utc)
            except Exception:
                pass
        if hasattr(entry, 'updated_parsed') and entry.updated_parsed:
            return datetime(*entry.updated_parsed[:6], tzinfo=pytz.utc)
        if hasattr(entry, 'published_parsed') and entry.published_parsed:
            return datetime(*entry.published_parsed[:6], tzinfo=pytz.utc)
    except Exception:
        pass
    return datetime.now(pytz.utc)


def fetch_feed(url: str, source_name: str) -> list:
    """Obtiene y parsea un feed RSS"""
    try:
        response = requests.get(url, headers=HEADERS, timeout=8)
        response.raise_for_status()
        feed = feedparser.parse(response.content)
        entries = []
        for entry in feed.entries[:20]:
            title = getattr(entry, 'title', '')
            summary = getattr(entry, 'summary', '') or getattr(entry, 'description', '')
            link = getattr(entry, 'link', '')
            pub_date = parse_entry_date(entry)
            if title:
                entries.append({
                    'title': title,
                    'title_es': title,      # se reemplaza con traducción
                    'summary': summary[:300] if summary else '',
                    'summary_es': '',
                    'link': link,
                    'date': pub_date,
                    'source': source_name,
                })
        return entries
    except requests.exceptions.Timeout:
        logger.warning(f"Timeout fetching {source_name}")
        return []
    except Exception as e:
        logger.warning(f"Error fetching {source_name}: {e}")
        return []


def get_all_news(hours_back: int = 24, translate: bool = True) -> list:
    """Obtiene todas las noticias de las últimas N horas, traducidas al español"""
    cutoff = datetime.now(pytz.utc) - timedelta(hours=hours_back)
    all_entries = []
    for url, name in NEWS_FEEDS:
        entries = fetch_feed(url, name)
        for entry in entries:
            try:
                entry_date = entry['date']
                if not entry_date.tzinfo:
                    entry_date = entry_date.replace(tzinfo=pytz.utc)
                if entry_date >= cutoff:
                    all_entries.append(entry)
            except Exception:
                all_entries.append(entry)

    all_entries.sort(key=lambda x: x['date'], reverse=True)

    # Traducir las primeras 15 noticias (limitar para no saturar)
    if translate and all_entries:
        top = translate_news_batch(all_entries[:15])
        all_entries = top + all_entries[15:]

    return all_entries


def filter_news_by_market(news_list: list, market_key: str) -> list:
    """Filtra noticias relevantes para un mercado específico"""
    keywords = COMMODITY_KEYWORDS.get(market_key, [])
    relevant = []
    for item in news_list:
        text = (item['title'] + ' ' + item.get('summary', '')).lower()
        if any(kw in text for kw in keywords):
            relevant.append(item)
    return relevant


def analyze_sentiment(news_list: list, market_key: str) -> dict:
    """Analiza el sentimiento de las noticias para un mercado"""
    market = MARKETS[market_key]
    bull_keywords = [kw.lower() for kw in market['keywords_bull']]
    bear_keywords = [kw.lower() for kw in market['keywords_bear']]

    bull_count = 0
    bear_count = 0
    bull_news = []
    bear_news = []
    neutral_news = []

    for item in news_list:
        # Analizar en inglés (original) para mejor precisión
        text = (item['title'] + ' ' + item.get('summary', '')).lower()
        is_bull = any(kw in text for kw in bull_keywords)
        is_bear = any(kw in text for kw in bear_keywords)

        if is_bull and not is_bear:
            bull_count += 1
            bull_news.append(item)
        elif is_bear and not is_bull:
            bear_count += 1
            bear_news.append(item)
        else:
            neutral_news.append(item)

    total = bull_count + bear_count + len(neutral_news)
    if total == 0:
        sentiment_score = 0
        sentiment_label = 'NEUTRAL'
        sentiment_emoji = '⚪'
    else:
        sentiment_score = (bull_count - bear_count) / max(bull_count + bear_count, 1)
        if sentiment_score > 0.5:
            sentiment_label = 'ALCISTA FUERTE'
            sentiment_emoji = '🟢🟢'
        elif sentiment_score > 0.2:
            sentiment_label = 'ALCISTA'
            sentiment_emoji = '🟢'
        elif sentiment_score < -0.5:
            sentiment_label = 'BAJISTA FUERTE'
            sentiment_emoji = '🔴🔴'
        elif sentiment_score < -0.2:
            sentiment_label = 'BAJISTA'
            sentiment_emoji = '🔴'
        else:
            sentiment_label = 'NEUTRAL'
            sentiment_emoji = '⚪'

    return {
        'score': sentiment_score,
        'label': sentiment_label,
        'emoji': sentiment_emoji,
        'bull_count': bull_count,
        'bear_count': bear_count,
        'neutral_count': len(neutral_news),
        'total': total,
        'bull_news': bull_news[:3],
        'bear_news': bear_news[:3],
        'all_news': news_list[:5],
    }


def format_news_date(dt: datetime) -> str:
    """Formatea fecha en hora Colombia 12h"""
    try:
        if not dt.tzinfo:
            dt = dt.replace(tzinfo=pytz.utc)
        col_time = dt.astimezone(COLOMBIA_TZ)
        return col_time.strftime('%d/%m %I:%M %p')
    except Exception:
        return 'N/A'


def get_market_news_analysis(market_key: str) -> dict:
    """Análisis completo de noticias para un mercado con traducción al español"""
    news = get_all_news(hours_back=24, translate=True)
    relevant = filter_news_by_market(news, market_key)
    # Traducir noticias relevantes si aún no lo están
    relevant_translated = translate_news_batch(relevant[:8])
    sentiment = analyze_sentiment(relevant, market_key)
    return {
        'news': relevant_translated,
        'sentiment': sentiment,
        'total_found': len(relevant),
        'market_key': market_key,
    }
