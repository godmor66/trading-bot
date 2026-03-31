import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import pytz
import logging
import threading
import time
from config import MARKETS, COLOMBIA_TZ, TRADING_SESSIONS

logger = logging.getLogger(__name__)

# ─── Caché en memoria (90 segundos TTL) ─────────────────────────────────────
_cache: dict = {}
_cache_lock = threading.Lock()
CACHE_TTL_SECONDS = 90


def get_price_data(ticker: str, period: str = '5d', interval: str = '1h') -> pd.DataFrame:
    """Obtiene datos reales del mercado desde Yahoo Finance (yfinance 1.x)"""
    try:
        df = yf.download(ticker, period=period, interval=interval,
                         auto_adjust=True, progress=False, multi_level_index=False)
        if df.empty:
            df = yf.download(ticker, period='2d', interval='1h',
                             auto_adjust=True, progress=False, multi_level_index=False)
        return df
    except Exception as e:
        logger.error(f"Error fetching {ticker}: {e}")
        return pd.DataFrame()


def get_current_price(ticker: str) -> dict:
    """Obtiene el precio actual en tiempo real"""
    try:
        df = yf.download(ticker, period='2d', interval='5m',
                         auto_adjust=True, progress=False, multi_level_index=False)
        if df.empty:
            return {}
        last = df.iloc[-1]
        prev = df.iloc[-2] if len(df) > 1 else last
        return {
            'price': float(last['Close']),
            'open': float(last['Open']),
            'high': float(last['High']),
            'low': float(last['Low']),
            'volume': float(last['Volume']),
            'prev_price': float(prev['Close']),
            'change': float(last['Close'] - prev['Close']),
            'change_pct': float(((last['Close'] - prev['Close']) / prev['Close']) * 100),
            'timestamp': df.index[-1],
        }
    except Exception as e:
        logger.error(f"Error getting current price for {ticker}: {e}")
        return {}


def calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
    """RSI - Índice de Fuerza Relativa"""
    delta = prices.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return rsi


def calculate_macd(prices: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    """MACD - Convergencia/Divergencia de Medias Móviles"""
    ema_fast = prices.ewm(span=fast, adjust=False).mean()
    ema_slow = prices.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def calculate_bollinger_bands(prices: pd.Series, period: int = 20, std_dev: float = 2.0):
    """Bandas de Bollinger"""
    middle = prices.rolling(window=period).mean()
    std = prices.rolling(window=period).std()
    upper = middle + (std * std_dev)
    lower = middle - (std * std_dev)
    return upper, middle, lower


def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """ATR - Rango Promedio Verdadero (mide volatilidad)"""
    high_low = df['High'] - df['Low']
    high_close = (df['High'] - df['Close'].shift()).abs()
    low_close = (df['Low'] - df['Close'].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    return atr


def calculate_stochastic(df: pd.DataFrame, k_period: int = 14, d_period: int = 3):
    """Oscilador Estocástico"""
    low_min = df['Low'].rolling(window=k_period).min()
    high_max = df['High'].rolling(window=k_period).max()
    k = 100 * (df['Close'] - low_min) / (high_max - low_min + 1e-10)
    d = k.rolling(window=d_period).mean()
    return k, d


def get_support_resistance(df: pd.DataFrame, lookback: int = 48) -> dict:
    """Calcula niveles de soporte y resistencia"""
    recent = df.tail(lookback)
    highs = recent['High'].nlargest(3).values
    lows = recent['Low'].nsmallest(3).values
    pivot = (recent['High'].iloc[-1] + recent['Low'].iloc[-1] + recent['Close'].iloc[-1]) / 3
    r1 = 2 * pivot - recent['Low'].iloc[-1]
    s1 = 2 * pivot - recent['High'].iloc[-1]
    r2 = pivot + (recent['High'].iloc[-1] - recent['Low'].iloc[-1])
    s2 = pivot - (recent['High'].iloc[-1] - recent['Low'].iloc[-1])
    return {
        'pivot': pivot,
        'resistance1': r1,
        'resistance2': r2,
        'support1': s1,
        'support2': s2,
        'recent_high': recent['High'].max(),
        'recent_low': recent['Low'].min(),
    }


def get_full_analysis(market_key: str, use_cache: bool = True) -> dict:
    """
    Análisis técnico completo de un mercado.
    Sirve desde caché (90s TTL) o hace fetch en tiempo real si está vencida.
    """
    import warnings
    warnings.filterwarnings('ignore', category=FutureWarning)

    # ── Revisar caché ────────────────────────────────────────────────────────
    if use_cache:
        with _cache_lock:
            cached = _cache.get(market_key)
        if cached and (time.time() - cached['ts']) < CACHE_TTL_SECONDS:
            return cached['data']

    return _fetch_full_analysis(market_key)


def _fetch_full_analysis(market_key: str) -> dict:
    """Obtiene análisis completo desde Yahoo Finance (sin caché)"""
    market = MARKETS[market_key]
    ticker = market['ticker']

    df_hourly = get_price_data(ticker, period='5d', interval='1h')
    df_daily = get_price_data(ticker, period='30d', interval='1d')

    if df_hourly.empty:
        return {'error': f"No se pudieron obtener datos para {market['name']}"}

    prices = df_hourly['Close']

    # Indicadores
    rsi_series = calculate_rsi(prices)
    macd_line, signal_line, histogram = calculate_macd(prices)
    upper_bb, middle_bb, lower_bb = calculate_bollinger_bands(prices)
    atr_series = calculate_atr(df_hourly)
    stoch_k, stoch_d = calculate_stochastic(df_hourly)

    # EMAs
    ema9 = prices.ewm(span=9, adjust=False).mean()
    ema20 = prices.ewm(span=20, adjust=False).mean()
    ema50 = prices.ewm(span=50, adjust=False).mean()

    # Valores actuales
    current_price = float(prices.iloc[-1])
    prev_price = float(prices.iloc[-2]) if len(prices) > 1 else current_price

    rsi = float(rsi_series.dropna().iloc[-1]) if not rsi_series.dropna().empty else 50.0
    macd = float(macd_line.dropna().iloc[-1]) if not macd_line.dropna().empty else 0.0
    macd_sig = float(signal_line.dropna().iloc[-1]) if not signal_line.dropna().empty else 0.0
    macd_hist = float(histogram.dropna().iloc[-1]) if not histogram.dropna().empty else 0.0
    macd_hist_prev = float(histogram.dropna().iloc[-2]) if len(histogram.dropna()) > 1 else 0.0
    upper_bb_val = float(upper_bb.dropna().iloc[-1]) if not upper_bb.dropna().empty else current_price * 1.02
    lower_bb_val = float(lower_bb.dropna().iloc[-1]) if not lower_bb.dropna().empty else current_price * 0.98
    middle_bb_val = float(middle_bb.dropna().iloc[-1]) if not middle_bb.dropna().empty else current_price
    atr_val = float(atr_series.dropna().iloc[-1]) if not atr_series.dropna().empty else current_price * 0.01
    ema9_val = float(ema9.iloc[-1])
    ema20_val = float(ema20.iloc[-1])
    ema50_val = float(ema50.iloc[-1])
    stoch_k_val = float(stoch_k.dropna().iloc[-1]) if not stoch_k.dropna().empty else 50.0
    stoch_d_val = float(stoch_d.dropna().iloc[-1]) if not stoch_d.dropna().empty else 50.0

    # Soporte/Resistencia
    sr = get_support_resistance(df_hourly)

    # High/Low últimas 24 horas
    df_24h = df_hourly.tail(24)
    high_24h = float(df_24h['High'].max())
    low_24h = float(df_24h['Low'].min())

    # Cambio precio
    price_change = current_price - prev_price
    price_change_pct = (price_change / prev_price) * 100 if prev_price != 0 else 0.0

    # Posición dentro de Bollinger Bands (0=lower, 1=upper)
    bb_range = upper_bb_val - lower_bb_val
    bb_position = (current_price - lower_bb_val) / bb_range if bb_range > 0 else 0.5

    # Volatilidad (ATR como % del precio)
    volatility_pct = (atr_val / current_price) * 100 if current_price > 0 else 0.0

    # Timestamp Colombia
    now_col = datetime.now(COLOMBIA_TZ)

    _result = {
        'market': market,
        'market_key': market_key,
        'current_price': current_price,
        'prev_price': prev_price,
        'price_change': price_change,
        'price_change_pct': price_change_pct,
        'rsi': rsi,
        'macd': macd,
        'macd_signal': macd_sig,
        'macd_histogram': macd_hist,
        'macd_histogram_prev': macd_hist_prev,
        'upper_bb': upper_bb_val,
        'lower_bb': lower_bb_val,
        'middle_bb': middle_bb_val,
        'bb_position': bb_position,
        'atr': atr_val,
        'volatility_pct': volatility_pct,
        'ema9': ema9_val,
        'ema20': ema20_val,
        'ema50': ema50_val,
        'stoch_k': stoch_k_val,
        'stoch_d': stoch_d_val,
        'high_24h': high_24h,
        'low_24h': low_24h,
        'support': sr,
        'timestamp': now_col,
        'df': df_hourly,
    }

    # ── Actualizar caché ─────────────────────────────────────────────────────
    with _cache_lock:
        _cache[market_key] = {'data': _result, 'ts': time.time()}

    return _result


def update_market_cache(market_key: str) -> dict:
    """
    Fuerza fetch en tiempo real, actualiza caché y guarda en BD.
    Llamada por el job cada 60 segundos.
    """
    from database import save_price, save_signal
    from signals import generate_signal

    result = _fetch_full_analysis(market_key)
    if 'error' not in result:
        save_price(market_key, result)
        signal = generate_signal(result)
        save_signal(market_key, result, signal)
    return result


def get_cache_info() -> dict:
    """Info del estado del caché (para diagnóstico)"""
    with _cache_lock:
        info = {}
        for mk, entry in _cache.items():
            age = int(time.time() - entry['ts'])
            info[mk] = {
                'age_seconds': age,
                'fresh': age < CACHE_TTL_SECONDS,
                'price': entry['data'].get('current_price', 0),
            }
    return info


def get_trading_session_status() -> dict:
    """Devuelve el estado actual de las sesiones de trading en hora Colombia"""
    now = datetime.now(COLOMBIA_TZ)
    current_hour = now.hour
    current_min = now.minute
    current_minutes = current_hour * 60 + current_min

    active_sessions = []
    next_sessions = []

    for session in TRADING_SESSIONS:
        start_min = session['start_h'] * 60 + session['start_m']
        end_min = session['end_h'] * 60 + session['end_m']

        if session.get('overnight', False):
            is_active = current_minutes >= start_min or current_minutes < end_min
        else:
            is_active = start_min <= current_minutes < end_min

        if is_active:
            active_sessions.append(session)
        else:
            next_sessions.append(session)

    return {
        'active': active_sessions,
        'upcoming': next_sessions[:2],
        'now': now,
        'day_of_week': now.weekday(),  # 0=Mon, 6=Sun
        'is_weekend': now.weekday() >= 5,
    }
