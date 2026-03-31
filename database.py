"""
Base de datos SQLite — Trading Master Bot
Guarda precios, señales, noticias y alertas enviadas en tiempo real
"""

import sqlite3
import json
import hashlib
import logging
import os
from datetime import datetime
import pytz

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'trading_bot.db')


def get_connection() -> sqlite3.Connection:
    """Crea una conexión nueva por llamada (thread-safe con SQLite)"""
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")   # escrituras concurrentes
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def init_db() -> None:
    """Crea todas las tablas e índices si no existen. Llamar una vez al inicio."""
    conn = get_connection()
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS prices (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                market_key  TEXT    NOT NULL,
                ticker      TEXT    NOT NULL,
                price       REAL    NOT NULL,
                open_price  REAL,
                high        REAL,
                low         REAL,
                volume      REAL,
                change_val  REAL,
                change_pct  REAL,
                rsi         REAL,
                macd        REAL,
                volatility  REAL,
                price_ts    TEXT    NOT NULL,
                created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS signals (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                market_key    TEXT    NOT NULL,
                signal        TEXT    NOT NULL,
                score         INTEGER NOT NULL,
                confidence    REAL    NOT NULL,
                price         REAL    NOT NULL,
                stop_loss     REAL,
                take_profit_1 REAL,
                take_profit_2 REAL,
                risk_reward   REAL,
                reasoning     TEXT,
                warnings      TEXT,
                timestamp     TEXT    NOT NULL,
                created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS news (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                market_key  TEXT,
                title       TEXT    NOT NULL,
                title_es    TEXT,
                summary     TEXT,
                source      TEXT,
                url         TEXT,
                sentiment   TEXT,
                title_hash  TEXT    UNIQUE,
                pub_date    TEXT,
                created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS alerts_sent (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id     INTEGER NOT NULL,
                market_key  TEXT    NOT NULL,
                signal      TEXT    NOT NULL,
                price       REAL    NOT NULL,
                sent_at     TEXT    NOT NULL DEFAULT (datetime('now'))
            );

            CREATE INDEX IF NOT EXISTS idx_prices_market_time
                ON prices(market_key, created_at);
            CREATE INDEX IF NOT EXISTS idx_signals_market_time
                ON signals(market_key, created_at);
            CREATE INDEX IF NOT EXISTS idx_news_market_time
                ON news(market_key, created_at);
            CREATE INDEX IF NOT EXISTS idx_alerts_chat_market
                ON alerts_sent(chat_id, market_key, sent_at);
        """)
        conn.commit()
        logger.info(f"Database initialized: {DB_PATH}")
    except Exception as e:
        logger.error(f"init_db error: {e}")
    finally:
        conn.close()


def save_price(market_key: str, analysis: dict) -> None:
    """Guarda snapshot de precio e indicadores técnicos"""
    conn = get_connection()
    try:
        from config import MARKETS
        ticker = MARKETS[market_key]['ticker']
        ts = analysis.get('timestamp', datetime.utcnow())
        if hasattr(ts, 'isoformat'):
            ts_str = ts.isoformat()
        else:
            ts_str = str(ts)

        conn.execute("""
            INSERT INTO prices
                (market_key, ticker, price, open_price, high, low, change_val,
                 change_pct, rsi, macd, volatility, price_ts)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            market_key,
            ticker,
            analysis.get('current_price'),
            float(analysis['df']['Open'].iloc[-1]) if 'df' in analysis and not analysis['df'].empty else None,
            analysis.get('high_24h'),
            analysis.get('low_24h'),
            analysis.get('price_change'),
            analysis.get('price_change_pct'),
            analysis.get('rsi'),
            analysis.get('macd'),
            analysis.get('volatility_pct'),
            ts_str,
        ))
        conn.commit()
    except Exception as e:
        logger.error(f"save_price error ({market_key}): {e}")
    finally:
        conn.close()


def save_signal(market_key: str, analysis: dict, signal: dict) -> None:
    """Guarda la señal de trading generada"""
    conn = get_connection()
    try:
        ts = analysis.get('timestamp', datetime.utcnow())
        ts_str = ts.isoformat() if hasattr(ts, 'isoformat') else str(ts)

        conn.execute("""
            INSERT INTO signals
                (market_key, signal, score, confidence, price,
                 stop_loss, take_profit_1, take_profit_2, risk_reward,
                 reasoning, warnings, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            market_key,
            signal.get('signal', ''),
            signal.get('score', 0),
            signal.get('confidence', 0.0),
            analysis.get('current_price', 0.0),
            signal.get('stop_loss'),
            signal.get('take_profit_1'),
            signal.get('take_profit_2'),
            signal.get('risk_reward'),
            json.dumps(signal.get('reasoning', []), ensure_ascii=False),
            json.dumps(signal.get('warnings', []), ensure_ascii=False),
            ts_str,
        ))
        conn.commit()
    except Exception as e:
        logger.error(f"save_signal error ({market_key}): {e}")
    finally:
        conn.close()


def save_news_batch(market_key: str, news_list: list) -> int:
    """Guarda noticias en lote (deduplica por hash de título). Devuelve cuántas se insertaron."""
    conn = get_connection()
    saved = 0
    try:
        for item in news_list:
            title = item.get('title', '')
            if not title:
                continue
            title_hash = hashlib.sha256(title.encode('utf-8', errors='ignore')).hexdigest()[:20]
            pub_date = item.get('date')
            pub_str = pub_date.isoformat() if hasattr(pub_date, 'isoformat') else str(pub_date) if pub_date else None
            try:
                conn.execute("""
                    INSERT OR IGNORE INTO news
                        (market_key, title, title_es, summary, source, url,
                         title_hash, pub_date)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    market_key,
                    title,
                    item.get('title_es', title),
                    item.get('summary_es') or item.get('summary', ''),
                    item.get('source', ''),
                    item.get('link', ''),
                    title_hash,
                    pub_str,
                ))
                if conn.execute("SELECT changes()").fetchone()[0]:
                    saved += 1
            except Exception:
                pass
        conn.commit()
    except Exception as e:
        logger.error(f"save_news_batch error: {e}")
    finally:
        conn.close()
    return saved


def record_alert_sent(chat_id: int, market_key: str, signal: str, price: float) -> None:
    """Registra que se envió una alerta (para evitar duplicados)"""
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO alerts_sent (chat_id, market_key, signal, price) VALUES (?, ?, ?, ?)",
            (chat_id, market_key, signal, price)
        )
        conn.commit()
    except Exception as e:
        logger.error(f"record_alert_sent error: {e}")
    finally:
        conn.close()


def was_alert_recently_sent(chat_id: int, market_key: str, signal: str,
                             within_minutes: int = 60) -> bool:
    """True si ya se envió esta alerta en los últimos N minutos"""
    conn = get_connection()
    try:
        row = conn.execute("""
            SELECT COUNT(*) as cnt FROM alerts_sent
            WHERE chat_id = ? AND market_key = ? AND signal = ?
              AND sent_at > datetime('now', ? || ' minutes')
        """, (chat_id, market_key, signal, f'-{within_minutes}')).fetchone()
        return row['cnt'] > 0
    except Exception as e:
        logger.error(f"was_alert_recently_sent error: {e}")
        return False
    finally:
        conn.close()


def get_signals_last_24h() -> list:
    """Devuelve todas las señales de las últimas 24 horas, más recientes primero"""
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT market_key, signal, score, confidence, price,
                   stop_loss, take_profit_1, take_profit_2, risk_reward,
                   reasoning, warnings, created_at
            FROM signals
            WHERE created_at > datetime('now', '-24 hours')
            ORDER BY created_at DESC
        """).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            try:
                d['reasoning'] = json.loads(d['reasoning'] or '[]')
            except Exception:
                d['reasoning'] = []
            try:
                d['warnings'] = json.loads(d['warnings'] or '[]')
            except Exception:
                d['warnings'] = []
            result.append(d)
        return result
    except Exception as e:
        logger.error(f"get_signals_last_24h error: {e}")
        return []
    finally:
        conn.close()


def get_prices_last_24h(market_key: str) -> list:
    """Devuelve los últimos precios guardados de un mercado (últimas 24h)"""
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT price, change_pct, rsi, volatility, created_at
            FROM prices
            WHERE market_key = ? AND created_at > datetime('now', '-24 hours')
            ORDER BY created_at DESC
        """, (market_key,)).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.error(f"get_prices_last_24h error: {e}")
        return []
    finally:
        conn.close()


def get_db_stats() -> dict:
    """Estadísticas de la base de datos para diagnóstico"""
    conn = get_connection()
    try:
        prices = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
        signals = conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
        news = conn.execute("SELECT COUNT(*) FROM news").fetchone()[0]
        alerts = conn.execute("SELECT COUNT(*) FROM alerts_sent").fetchone()[0]
        size_bytes = os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0
        return {
            'prices': prices,
            'signals': signals,
            'news': news,
            'alerts_sent': alerts,
            'size_kb': round(size_bytes / 1024, 1),
        }
    except Exception as e:
        logger.error(f"get_db_stats error: {e}")
        return {}
    finally:
        conn.close()


def cleanup_old_data(days: int = 7) -> dict:
    """Borra datos más antiguos de N días. Devuelve cuántas filas se borraron."""
    conn = get_connection()
    deleted = {}
    try:
        for table in ['prices', 'signals', 'news', 'alerts_sent']:
            time_col = 'created_at' if table != 'alerts_sent' else 'sent_at'
            cursor = conn.execute(
                f"DELETE FROM {table} WHERE {time_col} < datetime('now', ? || ' days')",
                (f'-{days}',)
            )
            deleted[table] = cursor.rowcount
        conn.commit()
        logger.info(f"Cleanup done ({days}d): {deleted}")
    except Exception as e:
        logger.error(f"cleanup_old_data error: {e}")
    finally:
        conn.close()
    return deleted
