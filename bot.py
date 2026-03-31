"""
╔══════════════════════════════════════════════════════════╗
║   TRADING MASTER BOT — ORO · PLATA · PETRÓLEO           ║
║   Análisis en Tiempo Real | Hora Colombia | XM + MT5     ║
╚══════════════════════════════════════════════════════════╝
"""

import asyncio
import logging
import json
import os
from datetime import datetime, timedelta

import pytz
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    BotCommand, BotCommandScopeDefault,
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    ContextTypes, MessageHandler, filters,
)
from telegram.constants import ParseMode

from config import BOT_TOKEN, COLOMBIA_TZ, MARKETS, SUBSCRIBERS_FILE
from market_data import get_full_analysis, get_trading_session_status, update_market_cache, get_cache_info
from news_fetcher import get_market_news_analysis, format_news_date, get_all_news
from signals import generate_signal, get_risk_level
from market_regime import detect_market_regime, format_regime_block
from database import (
    init_db, get_signals_last_24h, get_prices_last_24h, get_db_stats,
    record_alert_sent, was_alert_recently_sent, cleanup_old_data, save_news_batch
)

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('bot.log', encoding='utf-8'),
    ]
)
logger = logging.getLogger(__name__)

# ─── Persistencia de suscriptores ───────────────────────────────────────────

def load_subscribers() -> set:
    if os.path.exists(SUBSCRIBERS_FILE):
        try:
            with open(SUBSCRIBERS_FILE, 'r') as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()


def save_subscribers(subscribers: set):
    try:
        with open(SUBSCRIBERS_FILE, 'w') as f:
            json.dump(list(subscribers), f)
    except Exception as e:
        logger.error(f"Error saving subscribers: {e}")


subscribers: set = load_subscribers()

# ─── Helpers de formato ─────────────────────────────────────────────────────

def now_col_str() -> str:
    return datetime.now(COLOMBIA_TZ).strftime('%I:%M:%S %p | %d/%m/%Y')


def price_fmt(price: float, unit: str = '') -> str:
    if price >= 1000:
        return f"${price:,.2f} {unit}".strip()
    elif price >= 10:
        return f"${price:.3f} {unit}".strip()
    else:
        return f"${price:.4f} {unit}".strip()


def change_arrow(pct: float) -> str:
    if pct > 0:
        return f"🟢 +{pct:.2f}%"
    elif pct < 0:
        return f"🔴 {pct:.2f}%"
    return f"⚪ {pct:.2f}%"


def progress_bar(value: float, min_v: float, max_v: float, length: int = 10) -> str:
    if max_v == min_v:
        filled = length // 2
    else:
        pct = (value - min_v) / (max_v - min_v)
        filled = int(round(pct * length))
        filled = max(0, min(length, filled))
    bar = '█' * filled + '░' * (length - filled)
    return f"[{bar}]"


HEADER = """╔══════════════════════════════════════╗
║  📊 TRADING MASTER BOT - TIEMPO REAL  ║
║  🇨🇴 Hora Colombia | XM + MT5         ║
╚══════════════════════════════════════╝"""


# ─── Teclados ────────────────────────────────────────────────────────────────

def main_menu_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🥇 ORO", callback_data='market_gold'),
            InlineKeyboardButton("🥈 PLATA", callback_data='market_silver'),
        ],
        [
            InlineKeyboardButton("🛢️ WTI", callback_data='market_oil_wti'),
            InlineKeyboardButton("⛽ BRENT", callback_data='market_oil_brent'),
        ],
        [
            InlineKeyboardButton("📊 ANÁLISIS COMPLETO", callback_data='full_analysis'),
        ],
        [
            InlineKeyboardButton("📰 NOTICIAS EN VIVO", callback_data='all_news'),
            InlineKeyboardButton("🕐 HORARIOS", callback_data='horarios'),
        ],
        [
            InlineKeyboardButton("⚠️ RIESGO DE MERCADO", callback_data='risk_all'),
            InlineKeyboardButton("🔔 ALERTAS", callback_data='alerts_menu'),
        ],
        [
            InlineKeyboardButton("ℹ️ AYUDA", callback_data='help'),
        ],
    ])


def market_keyboard(market_key: str):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📈 Análisis Técnico", callback_data=f'analyze_{market_key}'),
            InlineKeyboardButton("🎯 Señal Trading", callback_data=f'signal_{market_key}'),
        ],
        [
            InlineKeyboardButton("📰 Noticias", callback_data=f'news_{market_key}'),
            InlineKeyboardButton("⚠️ Riesgo", callback_data=f'risk_{market_key}'),
        ],
        [
            InlineKeyboardButton("🏠 Menú Principal", callback_data='main_menu'),
        ],
    ])


def back_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Menú Principal", callback_data='main_menu')]
    ])


# ─── Mensajes de análisis ────────────────────────────────────────────────────

async def build_analysis_message(market_key: str) -> tuple[str, InlineKeyboardMarkup]:
    """Construye el mensaje de análisis técnico completo"""
    analysis = await asyncio.get_event_loop().run_in_executor(
        None, get_full_analysis, market_key
    )

    if 'error' in analysis:
        return f"❌ {analysis['error']}", back_keyboard()

    m = analysis['market']
    p = analysis['current_price']
    unit = m['unit']
    ts = analysis['timestamp'].strftime('%I:%M:%S %p')

    # Barras visuales
    rsi_bar = progress_bar(analysis['rsi'], 0, 100)
    bb_bar = progress_bar(analysis['bb_position'], 0, 1)

    # Indicadores RSI
    rsi_val = analysis['rsi']
    if rsi_val < 30:
        rsi_status = "🟢 Sobrevendido"
    elif rsi_val > 70:
        rsi_status = "🔴 Sobrecomprado"
    else:
        rsi_status = "⚪ Neutral"

    # Tendencia EMA
    price = analysis['current_price']
    if price > analysis['ema20'] > analysis['ema50']:
        trend = "⬆️ ALCISTA"
    elif price < analysis['ema20'] < analysis['ema50']:
        trend = "⬇️ BAJISTA"
    else:
        trend = "↔️ LATERAL"

    msg = f"""{HEADER}

{m['emoji']} *{m['name']}*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 *PRECIO ACTUAL:* `{price_fmt(p, unit)}`
📊 *CAMBIO 1H:* {change_arrow(analysis['price_change_pct'])}
📈 *TENDENCIA:* {trend}

⏰ *Hora Colombia:* `{ts}`

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📉 *INDICADORES TÉCNICOS*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

🔢 *RSI (14):* `{rsi_val:.1f}` — {rsi_status}
   {rsi_bar} `0 ◄──────── 100`

📊 *MACD:* `{analysis['macd']:.4f}` / Señal: `{analysis['macd_signal']:.4f}`
   Histograma: `{analysis['macd_histogram']:+.4f}`

📐 *BANDAS BOLLINGER:*
   Superior: `{price_fmt(analysis['upper_bb'], unit)}`
   Media:    `{price_fmt(analysis['middle_bb'], unit)}`
   Inferior: `{price_fmt(analysis['lower_bb'], unit)}`
   Posición: {bb_bar}

📏 *EMAs:*
   EMA9:  `{price_fmt(analysis['ema9'], unit)}`
   EMA20: `{price_fmt(analysis['ema20'], unit)}`
   EMA50: `{price_fmt(analysis['ema50'], unit)}`

🌡️ *Estocástico:* K=`{analysis['stoch_k']:.1f}` D=`{analysis['stoch_d']:.1f}`
⚡ *ATR (Volatilidad):* `{price_fmt(analysis['atr'], unit)}` ({analysis['volatility_pct']:.2f}%)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📊 *RANGO 24H*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🔺 Máximo: `{price_fmt(analysis['high_24h'], unit)}`
🔻 Mínimo: `{price_fmt(analysis['low_24h'], unit)}`

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🎯 *NIVELES CLAVE*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
R2: `{price_fmt(analysis['support']['resistance2'], unit)}`
R1: `{price_fmt(analysis['support']['resistance1'], unit)}`
🔷 Pivot: `{price_fmt(analysis['support']['pivot'], unit)}`
S1: `{price_fmt(analysis['support']['support1'], unit)}`
S2: `{price_fmt(analysis['support']['support2'], unit)}`

📍 MT5: `{m['mt5_symbol']}` | XM: `{m['xm_symbol']}`"""

    return msg, market_keyboard(market_key)


async def build_signal_message(market_key: str) -> tuple[str, InlineKeyboardMarkup]:
    """Construye el mensaje de señal de trading con régimen de mercado y noticias en español"""
    analysis = await asyncio.get_event_loop().run_in_executor(
        None, get_full_analysis, market_key
    )
    if 'error' in analysis:
        return f"❌ {analysis['error']}", back_keyboard()

    news_data = await asyncio.get_event_loop().run_in_executor(
        None, get_market_news_analysis, market_key
    )

    signal = generate_signal(analysis, news_data['sentiment'])
    regime_data = detect_market_regime(analysis, news_data['sentiment'], news_data['total_found'])

    m = analysis['market']
    p = analysis['current_price']
    unit = m['unit']
    ts = analysis['timestamp'].strftime('%I:%M:%S %p')

    conf_bar = progress_bar(signal['confidence'], 0, 100)
    reasoning_text = '\n'.join([f"  • {r}" for r in signal['reasoning']])
    warnings_text = '\n'.join([f"  {w}" for w in signal['warnings']]) if signal['warnings'] else "  ✅ Sin advertencias especiales"

    # Noticias en español (top 3)
    top_news = news_data['news'][:3]
    news_lines = []
    for item in top_news:
        col_date = format_news_date(item['date'])
        title_es = item.get('title_es') or item.get('title', '')
        bull_kws = [kw.lower() for kw in m['keywords_bull']]
        bear_kws = [kw.lower() for kw in m['keywords_bear']]
        raw_text = (item['title'] + item.get('summary', '')).lower()
        impact = "🟢" if any(k in raw_text for k in bull_kws) else \
                 "🔴" if any(k in raw_text for k in bear_kws) else "⚪"
        news_lines.append(f"  {impact} {title_es}")
        news_lines.append(f"     📅 `{col_date}` — _{item['source']}_")
    news_block = '\n'.join(news_lines) if news_lines else "  _Sin noticias recientes_"

    regime_block = format_regime_block(regime_data)

    # Alerta alta si el régimen es de riesgo alto
    regime_warning = ""
    if regime_data['is_high_risk']:
        primary = regime_data['primary']
        regime_warning = f"\n🚨 *ALERTA {primary['alerta']}:* {primary['consejo']}"

    msg = f"""{HEADER}

{m['emoji']} *{m['name']}*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 *PRECIO:* `{price_fmt(p, unit)}`
📊 *CAMBIO:* {change_arrow(analysis['price_change_pct'])}
⏰ *Hora Colombia:* `{ts}`
{regime_warning}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🎯 *SEÑAL DE TRADING*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{signal['signal_color']} *{signal['signal_emoji']} {signal['signal']}*

📊 *Puntuación:* `{signal['score']:+d}/15`
💪 *Confianza:* `{signal['confidence']:.0f}%`
   {conf_bar}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🔍 *POR QUÉ ESTA DECISIÓN*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{reasoning_text}

{regime_block}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📰 *NOTICIAS RECIENTES — EN ESPAÑOL*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{news_data['sentiment']['emoji']} Sentimiento: *{news_data['sentiment']['label']}*
  ✅ Alcistas: {news_data['sentiment']['bull_count']}  |  ❌ Bajistas: {news_data['sentiment']['bear_count']}

{news_block}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💼 *GESTIÓN DE OPERACIÓN*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🛑 *Stop Loss:*     `{price_fmt(signal['stop_loss'], unit)}`
🎯 *Take Profit 1:* `{price_fmt(signal['take_profit_1'], unit)}`
🎯 *Take Profit 2:* `{price_fmt(signal['take_profit_2'], unit)}`
⚖️ *Riesgo/Beneficio:* `1 : {signal['risk_reward']:.1f}`

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
⚠️ *ADVERTENCIAS DE RIESGO*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{warnings_text}

📍 *Broker XM:* `{m['xm_symbol']}` | *MT5:* `{m['mt5_symbol']}`
⚠️ _No es asesoramiento financiero. Opere con responsabilidad._"""

    return msg, market_keyboard(market_key)


async def build_news_message(market_key: str) -> tuple[str, InlineKeyboardMarkup]:
    """Construye el mensaje de noticias"""
    news_data = await asyncio.get_event_loop().run_in_executor(
        None, get_market_news_analysis, market_key
    )
    m = MARKETS[market_key]
    ts = datetime.now(COLOMBIA_TZ).strftime('%I:%M:%S %p')
    sent = news_data['sentiment']

    lines = [
        f"{HEADER}\n",
        f"{m['emoji']} *{m['name']} — NOTICIAS EN VIVO*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"⏰ Hora Colombia: `{ts}`",
        f"📊 Noticias últimas 24h: `{news_data['total_found']}`",
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "📰 *SENTIMIENTO DEL MERCADO*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"{sent['emoji']} *{sent['label']}*",
        f"  ✅ Noticias alcistas: {sent['bull_count']}",
        f"  ❌ Noticias bajistas: {sent['bear_count']}",
        f"  ⚪ Noticias neutras: {sent['neutral_count']}",
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "📋 *ÚLTIMAS NOTICIAS*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ]

    news_items = news_data['news'][:7]
    bull_kws = [kw.lower() for kw in MARKETS[market_key]['keywords_bull']]
    bear_kws = [kw.lower() for kw in MARKETS[market_key]['keywords_bear']]
    if not news_items:
        lines.append("_No se encontraron noticias recientes. Intente más tarde._")
    else:
        for i, item in enumerate(news_items, 1):
            col_date = format_news_date(item['date'])
            raw_text = (item['title'] + item.get('summary', '')).lower()
            impact = "🟢" if any(k in raw_text for k in bull_kws) else \
                     "🔴" if any(k in raw_text for k in bear_kws) else "⚪"
            # Mostrar título en español
            title_es = item.get('title_es') or item.get('title', '')
            title_orig = item.get('title', '')
            lines.append(f"\n{impact} *{i}.* {title_es}")
            # Resumen en español si existe
            summary_es = item.get('summary_es', '').strip()
            if summary_es and summary_es != title_es and len(summary_es) > 20:
                lines.append(f"   _{summary_es[:120]}..._")
            lines.append(f"   📅 `{col_date}` — _{item['source']}_")

    lines.append("\n🌐 _Noticias traducidas automáticamente al español_")
    lines.append("⚠️ _Fuentes: Reuters, OilPrice, Kitco, Yahoo Finance_")
    return '\n'.join(lines), market_keyboard(market_key)


async def build_risk_message(market_key: str) -> tuple[str, InlineKeyboardMarkup]:
    """Construye el mensaje de evaluación de riesgo"""
    analysis = await asyncio.get_event_loop().run_in_executor(
        None, get_full_analysis, market_key
    )
    if 'error' in analysis:
        return f"❌ {analysis['error']}", back_keyboard()

    risk = get_risk_level(analysis)
    # Para el régimen usamos sentimiento neutral por defecto en pantalla de riesgo
    news_data = await asyncio.get_event_loop().run_in_executor(
        None, get_market_news_analysis, market_key
    )
    regime_data = detect_market_regime(analysis, news_data['sentiment'], news_data['total_found'])
    regime_block = format_regime_block(regime_data)
    m = analysis['market']
    ts = analysis['timestamp'].strftime('%I:%M:%S %p')

    p = analysis['current_price']
    unit = m['unit']
    sl_distance = analysis['atr'] * 1.5

    msg = f"""{HEADER}

{m['emoji']} *{m['name']} — GESTIÓN DE RIESGO*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

⏰ *Hora Colombia:* `{ts}`
💰 *Precio:* `{price_fmt(p, unit)}`

{regime_block}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🌡️ *NIVEL DE RIESGO ACTUAL*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{risk['emoji']} *RIESGO {risk['level']}*

📊 Volatilidad ATR: `{analysis['volatility_pct']:.2f}%`
📈 Cambio reciente: `{abs(analysis['price_change_pct']):.2f}%`

💡 *Recomendación:*
   _{risk['advice']}_

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📐 *NIVELES CLAVE DE RIESGO*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

⚡ *ATR 14 periodos:* `{price_fmt(analysis['atr'], unit)}`

🛑 *Stop Loss recomendado:*
   Compra: `{price_fmt(p - sl_distance, unit)}`
   Venta:  `{price_fmt(p + sl_distance, unit)}`

🎯 *Take Profit 1 (2x ATR):*
   Compra: `{price_fmt(p + analysis['atr'] * 2, unit)}`
   Venta:  `{price_fmt(p - analysis['atr'] * 2, unit)}`

🎯 *Take Profit 2 (3.5x ATR):*
   Compra: `{price_fmt(p + analysis['atr'] * 3.5, unit)}`
   Venta:  `{price_fmt(p - analysis['atr'] * 3.5, unit)}`

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
⚠️ *ADVERTENCIAS PARA XM/MT5*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

🔹 Spread puede aumentar con alta volatilidad
🔹 Use órdenes limitadas en zonas clave
🔹 Nunca opere sin Stop Loss
🔹 Máximo 1-2% de cuenta por operación
🔹 Evite abrir posiciones en publicaciones económicas
🔹 Verifique horarios de sesión antes de operar

📊 *Símbolo XM:* `{m['xm_symbol']}`
📊 *Símbolo MT5:* `{m['mt5_symbol']}`"""

    return msg, market_keyboard(market_key)


async def build_horarios_message() -> tuple[str, InlineKeyboardMarkup]:
    """Construye el mensaje de horarios de trading"""
    session_info = await asyncio.get_event_loop().run_in_executor(
        None, get_trading_session_status
    )
    now = session_info['now']
    ts = now.strftime('%I:%M:%S %p')
    day_names = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']
    day = day_names[session_info['day_of_week']]

    lines = [
        f"{HEADER}\n",
        "🕐 *HORARIOS DE TRADING — HORA COLOMBIA*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"📅 {day} | ⏰ `{ts}`",
        "",
    ]

    if session_info['is_weekend']:
        lines += [
            "⚠️ *FIN DE SEMANA*",
            "Los mercados de futuros tienen liquidez reducida.",
            "Se recomienda no operar el fin de semana.",
            "",
        ]

    # Sesiones activas
    if session_info['active']:
        lines += [
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            "🟢 *SESIONES ACTIVAS AHORA*",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        ]
        for s in session_info['active']:
            lines.append(f"\n{s['quality']} *{s['name']}*")
            lines.append(f"   _{s['desc']}_")
            markets_names = ', '.join([MARKETS[mk]['emoji'] + ' ' + MARKETS[mk]['name'].split(' ')[0]
                                       for mk in s['best_for'] if mk in MARKETS])
            lines.append(f"   🎯 Mejor para: {markets_names}")
    else:
        lines += [
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            "🔴 *SIN SESIONES ACTIVAS*",
            "   Baja liquidez actual",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        ]

    # Todas las sesiones
    lines += [
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "📋 *TODAS LAS SESIONES (HORA COLOMBIA)*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "",
        "🌏 *Sesión Asiática*",
        "   ⏰ 07:00 PM — 04:00 AM",
        "   ⭐⭐ Baja liquidez",
        "   💡 Mejor para: Plata",
        "",
        "🇬🇧 *Sesión Londres*",
        "   ⏰ 03:00 AM — 12:00 PM",
        "   ⭐⭐⭐⭐ Alta liquidez",
        "   💡 Mejor para: Oro, Plata, Brent",
        "",
        "🇺🇸 *Sesión Nueva York*",
        "   ⏰ 08:00 AM — 05:00 PM",
        "   ⭐⭐⭐⭐⭐ Máxima liquidez",
        "   💡 Mejor para: Todos los mercados",
        "",
        "🔥 *VENTANA ÓPTIMA (Solapamiento)*",
        "   ⏰ 08:00 AM — 12:00 PM",
        "   🔥🔥🔥 MAYOR VOLATILIDAD Y OPORTUNIDADES",
        "   💡 Ideal para: Todos los mercados",
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "📅 *EVENTOS ECONÓMICOS CLAVE*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "⚠️ Evite operar 30min antes/después de:",
        "• 📊 NFP (1er Viernes de mes - 08:30 AM)",
        "• 🏦 Decisiones Fed (hora variable)",
        "• 💬 Discursos Fed/BCE/BOE",
        "• 📈 IPC/Inflación EE.UU. (08:30 AM)",
        "• 🛢️ EIA Reporte Petróleo (Miér 09:30 AM)",
    ]

    return '\n'.join(lines), back_keyboard()


async def build_full_analysis_message() -> tuple[str, InlineKeyboardMarkup]:
    """Análisis rápido de todos los mercados"""
    tasks = [
        asyncio.get_event_loop().run_in_executor(None, get_full_analysis, 'gold'),
        asyncio.get_event_loop().run_in_executor(None, get_full_analysis, 'silver'),
        asyncio.get_event_loop().run_in_executor(None, get_full_analysis, 'oil_wti'),
        asyncio.get_event_loop().run_in_executor(None, get_full_analysis, 'oil_brent'),
    ]
    results = await asyncio.gather(*tasks)

    ts = datetime.now(COLOMBIA_TZ).strftime('%I:%M:%S %p')

    lines = [
        f"{HEADER}\n",
        "📊 *ANÁLISIS COMPLETO — TODOS LOS MERCADOS*",
        f"⏰ Hora Colombia: `{ts}`",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ]

    keys = ['gold', 'silver', 'oil_wti', 'oil_brent']
    for i, analysis in enumerate(results):
        if 'error' in analysis:
            lines.append(f"\n❌ {MARKETS[keys[i]]['name']}: Error al obtener datos")
            continue

        m = analysis['market']
        p = analysis['current_price']
        unit = m['unit']

        # Señal rápida
        signal = generate_signal(analysis)
        sig_e = signal['signal_emoji']
        sig_s = signal['signal']

        # Tendencia
        if p > analysis['ema20'] > analysis['ema50']:
            trend = "⬆️"
        elif p < analysis['ema20'] < analysis['ema50']:
            trend = "⬇️"
        else:
            trend = "↔️"

        rsi_val = analysis['rsi']
        rsi_str = f"🔴{rsi_val:.0f}" if rsi_val > 70 else f"🟢{rsi_val:.0f}" if rsi_val < 30 else f"⚪{rsi_val:.0f}"

        lines += [
            f"\n{m['emoji']} *{m['name']}*",
            f"   💰 `{price_fmt(p, unit)}`  {change_arrow(analysis['price_change_pct'])}",
            f"   📊 RSI: {rsi_str} | Tendencia: {trend} | {sig_e} {sig_s}",
            "   ─────────────────────────",
        ]

    lines += [
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "💡 _Pulse en cada mercado para análisis detallado_",
    ]

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🥇 ORO detalle", callback_data='signal_gold'),
            InlineKeyboardButton("🥈 PLATA detalle", callback_data='signal_silver'),
        ],
        [
            InlineKeyboardButton("🛢️ WTI detalle", callback_data='signal_oil_wti'),
            InlineKeyboardButton("⛽ BRENT detalle", callback_data='signal_oil_brent'),
        ],
        [InlineKeyboardButton("🏠 Menú Principal", callback_data='main_menu')],
    ])

    return '\n'.join(lines), keyboard


# ─── Handlers de Comandos ────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    name = user.first_name or "Trader"
    ts = datetime.now(COLOMBIA_TZ).strftime('%I:%M %p | %d/%m/%Y')

    msg = f"""╔══════════════════════════════════════╗
║  🚀 TRADING MASTER BOT               ║
║  📊 ORO · PLATA · PETRÓLEO           ║
║  🇨🇴 Hora Colombia | XM + MT5         ║
╚══════════════════════════════════════╝

👋 Bienvenido, *{name}*!

⏰ `{ts}`

🎯 *Análisis en TIEMPO REAL de:*
  🥇 Oro (XAU/USD)
  🥈 Plata (XAG/USD)
  🛢️ Petróleo WTI
  ⛽ Petróleo Brent

📊 *Funcionalidades:*
  • Señales de compra/venta con razones
  • Análisis técnico completo (RSI, MACD, BB)
  • Noticias del mercado últimas 24h
  • Advertencias de riesgo en tiempo real
  • Mejores horarios para operar
  • Niveles de Stop Loss y Take Profit
  • Compatible con XM Broker y MT5

⚠️ _Este bot proporciona análisis educativo._
_No es asesoramiento financiero._"""

    await update.message.reply_text(
        msg,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=main_menu_keyboard()
    )


async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"{HEADER}\n\n🏠 *MENÚ PRINCIPAL*\n\nSeleccione una opción:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=main_menu_keyboard()
    )


async def cmd_gold(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ _Obteniendo datos en tiempo real..._", parse_mode=ParseMode.MARKDOWN)
    text, kb = await build_signal_message('gold')
    await msg.edit_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)


async def cmd_silver(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ _Obteniendo datos en tiempo real..._", parse_mode=ParseMode.MARKDOWN)
    text, kb = await build_signal_message('silver')
    await msg.edit_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)


async def cmd_petroleo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ _Obteniendo datos en tiempo real..._", parse_mode=ParseMode.MARKDOWN)
    text, kb = await build_signal_message('oil_wti')
    await msg.edit_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)


async def cmd_analisis(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ _Analizando todos los mercados..._", parse_mode=ParseMode.MARKDOWN)
    text, kb = await build_full_analysis_message()
    await msg.edit_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)


async def cmd_noticias(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ _Obteniendo y traduciendo noticias..._", parse_mode=ParseMode.MARKDOWN)
    news_data = await asyncio.get_event_loop().run_in_executor(None, get_all_news, 24)
    ts = datetime.now(COLOMBIA_TZ).strftime('%I:%M:%S %p')

    lines = [
        f"{HEADER}\n",
        "📰 *NOTICIAS EN VIVO — COMMODITIES (EN ESPAÑOL)*",
        f"⏰ Hora Colombia: `{ts}`",
        f"📊 Total noticias 24h: `{len(news_data)}`",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ]

    for i, item in enumerate(news_data[:10], 1):
        col_date = format_news_date(item['date'])
        title_es = item.get('title_es') or item.get('title', '')
        lines.append(f"\n📰 *{i}.* {title_es}")
        lines.append(f"   📅 `{col_date}` — _{item['source']}_")

    if not news_data:
        lines.append("\n_No se encontraron noticias recientes._")
    lines.append("\n🌐 _Noticias traducidas automáticamente al español_")

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🥇 Noticias Oro", callback_data='news_gold'),
            InlineKeyboardButton("🥈 Noticias Plata", callback_data='news_silver'),
        ],
        [
            InlineKeyboardButton("🛢️ Noticias WTI", callback_data='news_oil_wti'),
            InlineKeyboardButton("⛽ Noticias Brent", callback_data='news_oil_brent'),
        ],
        [InlineKeyboardButton("🏠 Menú Principal", callback_data='main_menu')],
    ])
    await msg.edit_text('\n'.join(lines), parse_mode=ParseMode.MARKDOWN, reply_markup=keyboard)


async def cmd_horarios(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ _Cargando horarios..._", parse_mode=ParseMode.MARKDOWN)
    text, kb = await build_horarios_message()
    await msg.edit_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)


async def cmd_subscribe(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    subscribers.add(chat_id)
    save_subscribers(subscribers)
    await update.message.reply_text(
        "🔔 *¡Alertas activadas!*\n\n"
        "Recibirás notificaciones cada 30 minutos con:\n"
        "• Resumen de precios\n"
        "• Señales de trading\n"
        "• Advertencias de mercado\n\n"
        "Usa /desuscribir para desactivar.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_unsubscribe(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    subscribers.discard(chat_id)
    save_subscribers(subscribers)
    await update.message.reply_text(
        "🔕 *Alertas desactivadas.*\nUsa /alertas para volver a suscribirte.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_ayuda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = f"""{HEADER}

ℹ️ *COMANDOS DISPONIBLES*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📊 *Análisis:*
/start — Menú principal
/analisis — Análisis completo todos los mercados
/oro — Señal ORO (XAU/USD)
/plata — Señal PLATA (XAG/USD)
/petroleo — Señal PETRÓLEO WTI
/noticias — Noticias en tiempo real
/horarios — Mejores horarios Colombia

🔔 *Alertas:*
/alertas — Activar alertas automáticas (30 min)
/desuscribir — Desactivar alertas

ℹ️ *Información:*
/ayuda — Este menú

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 *CÓMO INTERPRETAR LAS SEÑALES*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

⬆️⬆️⬆️ COMPRA FUERTE — Alta probabilidad alcista
⬆️⬆️ COMPRA — Señal alcista
⬆️ COMPRA DÉBIL — Ligero sesgo alcista
⏸️ NEUTRAL — Esperar mejor señal
⬇️ VENTA DÉBIL — Ligero sesgo bajista
⬇️⬇️ VENTA — Señal bajista
⬇️⬇️⬇️ VENTA FUERTE — Alta probabilidad bajista

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
⚠️ *DESCARGO DE RESPONSABILIDAD*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Este bot es solo para fines educativos.
Las señales NO son asesoramiento financiero.
Opere siempre con gestión de riesgo adecuada."""
    await update.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN, reply_markup=back_keyboard())


async def cmd_historial(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Muestra historial de señales de las últimas 24h desde la base de datos"""
    msg = await update.message.reply_text("⏳ _Cargando historial..._", parse_mode=ParseMode.MARKDOWN)
    rows = get_signals_last_24h()
    ts = datetime.now(COLOMBIA_TZ).strftime('%I:%M:%S %p')
    import pytz
    from collections import defaultdict

    lines = [
        f"{HEADER}\n",
        "📋 *HISTORIAL DE SEÑALES — ÚLTIMAS 24H*",
        f"⏰ Hora Colombia: `{ts}`",
        f"📊 Total señales guardadas: `{len(rows)}`",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ]

    if not rows:
        lines += [
            "\n_No hay señales registradas aún._",
            "_El sistema guarda señales en tiempo real cada 60 segundos._",
            "_Espere unos minutos y vuelva a consultar._",
        ]
    else:
        by_market = defaultdict(list)
        for row in rows:
            by_market[row['market_key']].append(row)

        for mk in ['gold', 'silver', 'oil_wti', 'oil_brent']:
            market_rows = by_market.get(mk, [])
            if not market_rows:
                continue
            m = MARKETS[mk]
            lines.append(f"\n{m['emoji']} *{m['name']}*")
            for row in market_rows[:6]:
                try:
                    dt_utc = datetime.fromisoformat(row['created_at']).replace(tzinfo=pytz.utc)
                    dt_col = dt_utc.astimezone(COLOMBIA_TZ)
                    time_str = dt_col.strftime('%I:%M %p')
                except Exception:
                    time_str = '??:??'
                score = row['score']
                conf = row['confidence']
                sig = row['signal']
                price = row['price']
                if 'COMPRA FUERTE' in sig:
                    sig_e = '⬆️⬆️⬆️'
                elif 'COMPRA' in sig:
                    sig_e = '⬆️⬆️'
                elif 'VENTA FUERTE' in sig:
                    sig_e = '⬇️⬇️⬇️'
                elif 'VENTA' in sig:
                    sig_e = '⬇️⬇️'
                else:
                    sig_e = '⏸️'
                lines.append(
                    f"  `{time_str}` {sig_e} *{sig}*"
                )
                lines.append(
                    f"    💰`{price_fmt(price, m['unit'])}` | Score:`{score:+d}` | Conf:`{conf:.0f}%`"
                )

    lines += [
        "\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "⚡ _Actualización automática cada 60 segundos_",
        "⚠️ _No es asesoramiento financiero_",
    ]
    await msg.edit_text('\n'.join(lines), parse_mode=ParseMode.MARKDOWN, reply_markup=back_keyboard())


async def cmd_estado(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Estado del sistema, caché y base de datos"""
    msg = await update.message.reply_text("⏳ _Verificando estado del sistema..._", parse_mode=ParseMode.MARKDOWN)
    stats = get_db_stats()
    cache_info = get_cache_info()
    ts = datetime.now(COLOMBIA_TZ).strftime('%I:%M:%S %p')

    lines = [
        f"{HEADER}\n",
        "🖥️ *ESTADO DEL SISTEMA*",
        f"⏰ Hora Colombia: `{ts}`",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "",
        "💾 *BASE DE DATOS (SQLite)*",
        f"  📊 Precios guardados: `{stats.get('prices', 0):,}`",
        f"  🎯 Señales guardadas: `{stats.get('signals', 0):,}`",
        f"  📰 Noticias guardadas: `{stats.get('news', 0):,}`",
        f"  🔔 Alertas enviadas: `{stats.get('alerts_sent', 0):,}`",
        f"  💿 Tamaño DB: `{stats.get('size_kb', 0)} KB`",
        "",
        "⚡ *CACHÉ EN MEMORIA (TTL: 90s)*",
    ]
    for mk, info in cache_info.items():
        m = MARKETS[mk]
        status = "🟢 Fresca" if info['fresh'] else "🔴 Vencida"
        lines.append(
            f"  {m['emoji']} {m['name'].split(' ')[0]}: "
            f"`{price_fmt(info['price'], m['unit'])}` — {status} ({info['age_seconds']}s)"
        )

    lines += [
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "🔔 *ALERTAS*",
        f"  👥 Suscriptores activos: `{len(subscribers)}`",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "⚙️ *JOBS ACTIVOS*",
        "  ⚡ Actualización tiempo real: cada 60s",
        "  🔔 Alertas mercado: cada 30 min",
        "  🕐 Alertas sesiones: cada 1 min",
        "  🧹 Limpieza DB: cada 7 días",
    ]
    await msg.edit_text('\n'.join(lines), parse_mode=ParseMode.MARKDOWN, reply_markup=back_keyboard())


# ─── Callback Query Handler ──────────────────────────────────────────────────

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    loading_msg = "⏳ _Obteniendo datos en tiempo real..._"

    try:
        if data == 'main_menu':
            await query.edit_message_text(
                f"{HEADER}\n\n🏠 *MENÚ PRINCIPAL*\n\nSeleccione una opción:",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=main_menu_keyboard()
            )

        elif data.startswith('market_'):
            market_key = data.replace('market_', '')
            m = MARKETS[market_key]
            await query.edit_message_text(
                f"{m['emoji']} *{m['name']}*\n\nSeleccione qué desea ver:",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=market_keyboard(market_key)
            )

        elif data.startswith('analyze_'):
            market_key = data.replace('analyze_', '')
            await query.edit_message_text(loading_msg, parse_mode=ParseMode.MARKDOWN)
            text, kb = await build_analysis_message(market_key)
            await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

        elif data.startswith('signal_'):
            market_key = data.replace('signal_', '')
            await query.edit_message_text(loading_msg, parse_mode=ParseMode.MARKDOWN)
            text, kb = await build_signal_message(market_key)
            await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

        elif data.startswith('news_'):
            market_key = data.replace('news_', '')
            await query.edit_message_text("⏳ _Buscando noticias..._", parse_mode=ParseMode.MARKDOWN)
            text, kb = await build_news_message(market_key)
            await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

        elif data.startswith('risk_') and data != 'risk_all':
            market_key = data.replace('risk_', '')
            await query.edit_message_text(loading_msg, parse_mode=ParseMode.MARKDOWN)
            text, kb = await build_risk_message(market_key)
            await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

        elif data == 'risk_all':
            await query.edit_message_text("⏳ _Analizando riesgos..._", parse_mode=ParseMode.MARKDOWN)
            lines = [f"{HEADER}\n", "⚠️ *RESUMEN DE RIESGO — TODOS LOS MERCADOS*",
                     f"⏰ Hora Colombia: `{datetime.now(COLOMBIA_TZ).strftime('%I:%M %p')}`",
                     "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"]
            for mk in MARKETS:
                a = await asyncio.get_event_loop().run_in_executor(None, get_full_analysis, mk)
                if 'error' not in a:
                    risk = get_risk_level(a)
                    m = MARKETS[mk]
                    lines.append(f"\n{m['emoji']} *{m['name']}*")
                    lines.append(f"   {risk['emoji']} Riesgo {risk['level']}")
                    lines.append(f"   Vol: {a['volatility_pct']:.2f}% | Cambio: {a['price_change_pct']:+.2f}%")
            kb = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("🥇 Riesgo Oro", callback_data='risk_gold'),
                    InlineKeyboardButton("🥈 Riesgo Plata", callback_data='risk_silver'),
                ],
                [
                    InlineKeyboardButton("🛢️ Riesgo WTI", callback_data='risk_oil_wti'),
                    InlineKeyboardButton("⛽ Riesgo Brent", callback_data='risk_oil_brent'),
                ],
                [InlineKeyboardButton("🏠 Menú Principal", callback_data='main_menu')],
            ])
            await query.edit_message_text('\n'.join(lines), parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

        elif data == 'full_analysis':
            await query.edit_message_text("⏳ _Analizando todos los mercados..._", parse_mode=ParseMode.MARKDOWN)
            text, kb = await build_full_analysis_message()
            await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

        elif data == 'horarios':
            text, kb = await build_horarios_message()
            await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

        elif data == 'all_news':
            await query.edit_message_text("⏳ _Obteniendo y traduciendo noticias..._", parse_mode=ParseMode.MARKDOWN)
            news_data = await asyncio.get_event_loop().run_in_executor(None, get_all_news, 24)
            ts = datetime.now(COLOMBIA_TZ).strftime('%I:%M:%S %p')
            lines = [f"{HEADER}\n", "📰 *NOTICIAS EN VIVO — COMMODITIES (EN ESPAÑOL)*",
                     f"⏰ Hora Colombia: `{ts}`", f"📊 Total 24h: `{len(news_data)}`",
                     "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"]
            for i, item in enumerate(news_data[:10], 1):
                col_date = format_news_date(item['date'])
                title_es = item.get('title_es') or item.get('title', '')
                lines.append(f"\n📰 *{i}.* {title_es}")
                lines.append(f"   📅 `{col_date}` — _{item['source']}_")
            if not news_data:
                lines.append("\n_No hay noticias disponibles._")
            lines.append("\n🌐 _Noticias traducidas automáticamente al español_")
            kb = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("🥇 Noticias Oro", callback_data='news_gold'),
                    InlineKeyboardButton("🥈 Noticias Plata", callback_data='news_silver'),
                ],
                [
                    InlineKeyboardButton("🛢️ Noticias WTI", callback_data='news_oil_wti'),
                    InlineKeyboardButton("⛽ Noticias Brent", callback_data='news_oil_brent'),
                ],
                [InlineKeyboardButton("🏠 Menú Principal", callback_data='main_menu')],
            ])
            await query.edit_message_text('\n'.join(lines), parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

        elif data == 'alerts_menu':
            chat_id = update.effective_chat.id
            is_sub = chat_id in subscribers
            status = "🟢 ACTIVAS" if is_sub else "🔴 INACTIVAS"
            action_btn = "🔕 Desactivar Alertas" if is_sub else "🔔 Activar Alertas"
            action_cb = "unsubscribe" if is_sub else "subscribe"
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton(action_btn, callback_data=action_cb)],
                [InlineKeyboardButton("🏠 Menú Principal", callback_data='main_menu')],
            ])
            await query.edit_message_text(
                f"{HEADER}\n\n🔔 *ALERTAS AUTOMÁTICAS*\n\n"
                f"Estado: *{status}*\n\n"
                "Las alertas incluyen:\n"
                "• Precios en tiempo real\n"
                "• Señales de trading\n"
                "• Advertencias de mercado\n"
                "• Frecuencia: cada 30 minutos",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=kb
            )

        elif data == 'subscribe':
            chat_id = update.effective_chat.id
            subscribers.add(chat_id)
            save_subscribers(subscribers)
            await query.edit_message_text(
                "🔔 *¡Alertas activadas!*\n\nRecibirás actualizaciones cada 30 minutos.",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=back_keyboard()
            )

        elif data == 'unsubscribe':
            chat_id = update.effective_chat.id
            subscribers.discard(chat_id)
            save_subscribers(subscribers)
            await query.edit_message_text(
                "🔕 *Alertas desactivadas.*",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=back_keyboard()
            )

        elif data == 'help':
            msg = f"""{HEADER}

ℹ️ *COMANDOS DISPONIBLES*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

/start — Menú principal
/analisis — Todos los mercados
/oro — Análisis Oro
/plata — Análisis Plata
/petroleo — Análisis Petróleo WTI
/noticias — Noticias en vivo
/horarios — Horarios Colombia
/alertas — Activar alertas
/ayuda — Ayuda

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
⚠️ _No es asesoramiento financiero_"""
            await query.edit_message_text(msg, parse_mode=ParseMode.MARKDOWN, reply_markup=back_keyboard())

    except Exception as e:
        logger.error(f"Error in callback {data}: {e}")
        try:
            await query.edit_message_text(
                f"❌ Error al procesar la solicitud. Intente de nuevo.\n`{str(e)[:100]}`",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=back_keyboard()
            )
        except Exception:
            pass


# ─── Jobs de alertas automáticas ────────────────────────────────────────────

async def job_realtime_update(context: ContextTypes.DEFAULT_TYPE):
    """
    Job principal de tiempo real — corre cada 60 segundos.
    Actualiza caché, guarda en BD y envía alertas por señales fuertes.
    """
    loop = asyncio.get_event_loop()
    for mk in ['gold', 'silver', 'oil_wti', 'oil_brent']:
        try:
            analysis = await loop.run_in_executor(None, update_market_cache, mk)
            if 'error' in analysis or not subscribers:
                continue

            signal = generate_signal(analysis)
            # Solo notificar señales fuertes (score >= 4)
            if abs(signal['score']) < 4:
                continue

            m = MARKETS[mk]
            p = analysis['current_price']
            unit = m['unit']

            for chat_id in list(subscribers):
                if was_alert_recently_sent(chat_id, mk, signal['signal'], within_minutes=60):
                    continue
                try:
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=(
                            f"⚡ *SEÑAL EN TIEMPO REAL*\n"
                            f"{m['emoji']} *{m['name']}*\n\n"
                            f"💰 `{price_fmt(p, unit)}`  "
                            f"{change_arrow(analysis['price_change_pct'])}\n"
                            f"{signal['signal_emoji']} *{signal['signal']}*\n"
                            f"💪 Confianza: `{signal['confidence']:.0f}%`\n\n"
                            f"🛑 SL: `{price_fmt(signal['stop_loss'], unit)}`\n"
                            f"🎯 TP1: `{price_fmt(signal['take_profit_1'], unit)}`\n\n"
                            f"_/historial para ver registro completo_"
                        ),
                        parse_mode=ParseMode.MARKDOWN,
                        reply_markup=market_keyboard(mk),
                    )
                    record_alert_sent(chat_id, mk, signal['signal'], p)
                except Exception as e:
                    logger.warning(f"RT alert failed {chat_id}: {e}")
                    if 'blocked' in str(e).lower() or 'not found' in str(e).lower():
                        subscribers.discard(chat_id)
                        save_subscribers(subscribers)
        except Exception as e:
            logger.error(f"job_realtime_update error ({mk}): {e}")


async def job_cleanup_db(context: ContextTypes.DEFAULT_TYPE):
    """Limpia datos de más de 7 días de la base de datos"""
    deleted = cleanup_old_data(days=7)
    logger.info(f"DB cleanup: {deleted}")


async def job_market_alert(context: ContextTypes.DEFAULT_TYPE):
    """Job que envía alertas de mercado cada 30 minutos"""
    if not subscribers:
        return

    ts = datetime.now(COLOMBIA_TZ).strftime('%I:%M %p')
    lines = [
        f"⏰ *ALERTA DE MERCADO — {ts}*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ]

    has_alert = False
    for mk in ['gold', 'silver', 'oil_wti', 'oil_brent']:
        try:
            analysis = await asyncio.get_event_loop().run_in_executor(None, get_full_analysis, mk)
            if 'error' in analysis:
                continue
            signal = generate_signal(analysis)
            m = MARKETS[mk]
            p = analysis['current_price']
            unit = m['unit']

            # Solo alertar si hay señal fuerte
            if abs(signal['score']) >= 4:
                has_alert = True
                lines.append(f"\n{m['emoji']} *{m['name']}*")
                lines.append(f"   💰 `{price_fmt(p, unit)}`  {change_arrow(analysis['price_change_pct'])}")
                lines.append(f"   {signal['signal_emoji']} *{signal['signal']}* ({signal['confidence']:.0f}% confianza)")
                if signal['warnings']:
                    for w in signal['warnings'][:2]:
                        lines.append(f"   {w}")
        except Exception as e:
            logger.error(f"Error in market alert for {mk}: {e}")

    if not has_alert:
        return  # No enviar si no hay señales importantes

    lines.append("\n_Use /analisis para ver análisis completo_")
    msg = '\n'.join(lines)

    for chat_id in list(subscribers):
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=msg,
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=main_menu_keyboard()
            )
        except Exception as e:
            logger.warning(f"Could not send alert to {chat_id}: {e}")
            if 'blocked' in str(e).lower() or 'not found' in str(e).lower():
                subscribers.discard(chat_id)
                save_subscribers(subscribers)


async def job_session_alert(context: ContextTypes.DEFAULT_TYPE):
    """Alerta de inicio de sesión de trading"""
    if not subscribers:
        return
    session_info = get_trading_session_status()
    now = session_info['now']
    hour = now.hour
    minute = now.minute

    # Alertar al inicio de sesiones clave
    alerts = {
        (3, 0): "🇬🇧 *Sesión Londres ABIERTA*\nAlta liquidez en Oro, Plata y Brent",
        (8, 0): "🇺🇸 *Sesión Nueva York ABIERTA*\n🔥 VENTANA ÓPTIMA ACTIVA — Todos los mercados",
        (12, 0): "⚠️ *Cierre solapamiento Londres/NY*\nLiquidez reducirá en próximas horas",
        (17, 0): "🔴 *Sesión Nueva York CERRADA*\nBaja liquidez hasta apertura asiática",
    }

    alert_msg = alerts.get((hour, minute))
    if alert_msg and minute == 0:
        ts = now.strftime('%I:%M %p')
        full_msg = f"⏰ `{ts}` — 🇨🇴 Hora Colombia\n\n{alert_msg}"
        for chat_id in list(subscribers):
            try:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=full_msg,
                    parse_mode=ParseMode.MARKDOWN,
                )
            except Exception:
                pass


# ─── Setup y Main ────────────────────────────────────────────────────────────

async def post_init(application: Application):
    """Configura el bot al iniciar"""
    # Inicializar base de datos SQLite
    init_db()
    commands = [
        BotCommand("start", "Menú principal"),
        BotCommand("analisis", "Análisis completo todos los mercados"),
        BotCommand("oro", "Señal y análisis ORO (XAU/USD)"),
        BotCommand("plata", "Señal y análisis PLATA (XAG/USD)"),
        BotCommand("petroleo", "Señal y análisis PETRÓLEO WTI"),
        BotCommand("noticias", "Noticias en tiempo real (24h) en español"),
        BotCommand("horarios", "Mejores horarios para operar (Colombia)"),
        BotCommand("historial", "Historial de señales últimas 24h"),
        BotCommand("estado", "Estado del sistema y base de datos"),
        BotCommand("alertas", "Activar alertas automáticas"),
        BotCommand("desuscribir", "Desactivar alertas"),
        BotCommand("ayuda", "Lista de comandos y ayuda"),
    ]
    await application.bot.set_my_commands(commands, scope=BotCommandScopeDefault())
    logger.info("Bot commands configured + DB initialized")


def main():
    logger.info("Starting Trading Master Bot...")

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    # Handlers de comandos
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("menu", cmd_menu))
    app.add_handler(CommandHandler("oro", cmd_gold))
    app.add_handler(CommandHandler("plata", cmd_silver))
    app.add_handler(CommandHandler("petroleo", cmd_petroleo))
    app.add_handler(CommandHandler("analisis", cmd_analisis))
    app.add_handler(CommandHandler("noticias", cmd_noticias))
    app.add_handler(CommandHandler("horarios", cmd_horarios))
    app.add_handler(CommandHandler("alertas", cmd_subscribe))
    app.add_handler(CommandHandler("desuscribir", cmd_unsubscribe))
    app.add_handler(CommandHandler("ayuda", cmd_ayuda))
    app.add_handler(CommandHandler("historial", cmd_historial))
    app.add_handler(CommandHandler("estado", cmd_estado))

    # Callback handler
    app.add_handler(CallbackQueryHandler(callback_handler))

    # Job Queue
    job_queue = app.job_queue
    # ⚡ Tiempo real — actualiza caché + BD + alertas cada 60s
    job_queue.run_repeating(job_realtime_update, interval=60, first=30)
    # 🔔 Resumen de mercado cada 30 minutos
    job_queue.run_repeating(job_market_alert, interval=1800, first=120)
    # 🕐 Alertas de apertura de sesiones cada minuto
    job_queue.run_repeating(job_session_alert, interval=60, first=15)
    # 🧹 Limpieza de BD cada 7 días
    job_queue.run_repeating(job_cleanup_db, interval=604800, first=3600)

    logger.info("Trading Master Bot iniciado correctamente")
    logger.info("Jobs: RT(60s) | Alertas(30min) | Sesiones(1min) | Cleanup(7d)")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == '__main__':
    main()
