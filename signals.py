from datetime import datetime
from config import COLOMBIA_TZ


def generate_signal(analysis: dict, news_sentiment: dict = None) -> dict:
    """
    Genera señal de trading basada en indicadores técnicos + sentimiento de noticias.
    Sistema de puntuación: -10 a +10
    """
    if 'error' in analysis:
        return {'signal': 'ERROR', 'score': 0, 'confidence': 0, 'reasoning': []}

    score = 0
    reasoning = []
    warnings = []

    price = analysis['current_price']
    rsi = analysis['rsi']
    macd_hist = analysis['macd_histogram']
    macd_hist_prev = analysis['macd_histogram_prev']
    bb_pos = analysis['bb_position']
    ema9 = analysis['ema9']
    ema20 = analysis['ema20']
    ema50 = analysis['ema50']
    stoch_k = analysis['stoch_k']
    stoch_d = analysis['stoch_d']
    atr = analysis['atr']
    volatility_pct = analysis['volatility_pct']

    # ── RSI ──────────────────────────────────────────
    if rsi <= 25:
        score += 4
        reasoning.append(f"🟢 RSI {rsi:.1f} — Sobreventa extrema, rebote probable")
    elif rsi <= 30:
        score += 3
        reasoning.append(f"🟢 RSI {rsi:.1f} — Zona de sobreventa, señal de compra")
    elif rsi <= 38:
        score += 2
        reasoning.append(f"🟡 RSI {rsi:.1f} — Ligeramente sobrevendido")
    elif rsi <= 45:
        score += 1
        reasoning.append(f"🟡 RSI {rsi:.1f} — Neutral con sesgo alcista")
    elif rsi >= 75:
        score -= 4
        reasoning.append(f"🔴 RSI {rsi:.1f} — Sobrecompra extrema, corrección probable")
    elif rsi >= 70:
        score -= 3
        reasoning.append(f"🔴 RSI {rsi:.1f} — Zona de sobrecompra, señal de venta")
    elif rsi >= 62:
        score -= 2
        reasoning.append(f"🟡 RSI {rsi:.1f} — Ligeramente sobrecomprado")
    elif rsi >= 55:
        score -= 1
        reasoning.append(f"🟡 RSI {rsi:.1f} — Neutral con sesgo bajista")
    else:
        reasoning.append(f"⚪ RSI {rsi:.1f} — Zona neutral")

    # ── MACD ─────────────────────────────────────────
    if macd_hist > 0 and macd_hist > macd_hist_prev:
        score += 2
        reasoning.append(f"🟢 MACD histograma creciente ({macd_hist:.4f}) — Momentum alcista")
    elif macd_hist > 0 and macd_hist <= macd_hist_prev:
        score += 1
        reasoning.append(f"🟡 MACD positivo pero perdiendo fuerza — Cautela alcista")
    elif macd_hist < 0 and macd_hist < macd_hist_prev:
        score -= 2
        reasoning.append(f"🔴 MACD histograma cayendo ({macd_hist:.4f}) — Momentum bajista")
    elif macd_hist < 0 and macd_hist >= macd_hist_prev:
        score -= 1
        reasoning.append(f"🟡 MACD negativo pero recuperándose — Cautela bajista")
    else:
        reasoning.append(f"⚪ MACD en cruce — Sin dirección clara")

    # ── Bandas de Bollinger ───────────────────────────
    if bb_pos < 0.05:
        score += 3
        reasoning.append(f"🟢 Precio tocando Banda Inferior de Bollinger — Zona de compra")
    elif bb_pos < 0.15:
        score += 2
        reasoning.append(f"🟢 Precio cerca de Banda Inferior — Soporte técnico")
    elif bb_pos < 0.25:
        score += 1
        reasoning.append(f"🟡 Precio en parte baja de Bollinger")
    elif bb_pos > 0.95:
        score -= 3
        reasoning.append(f"🔴 Precio tocando Banda Superior de Bollinger — Zona de venta")
    elif bb_pos > 0.85:
        score -= 2
        reasoning.append(f"🔴 Precio cerca de Banda Superior — Resistencia técnica")
    elif bb_pos > 0.75:
        score -= 1
        reasoning.append(f"🟡 Precio en parte alta de Bollinger")
    else:
        reasoning.append(f"⚪ Precio dentro de Bollinger ({bb_pos:.0%} del rango)")

    # ── Tendencia EMA ─────────────────────────────────
    if price > ema9 > ema20 > ema50:
        score += 2
        reasoning.append(f"🟢 Tendencia alcista confirmada (Precio > EMA9 > EMA20 > EMA50)")
    elif price > ema20 > ema50:
        score += 1
        reasoning.append(f"🟢 Tendencia alcista (Precio > EMA20 > EMA50)")
    elif price < ema9 < ema20 < ema50:
        score -= 2
        reasoning.append(f"🔴 Tendencia bajista confirmada (Precio < EMA9 < EMA20 < EMA50)")
    elif price < ema20 < ema50:
        score -= 1
        reasoning.append(f"🔴 Tendencia bajista (Precio < EMA20 < EMA50)")
    else:
        reasoning.append(f"⚪ Tendencia mixta — EMAs sin alineación clara")

    # ── Estocástico ───────────────────────────────────
    if stoch_k < 20 and stoch_k > stoch_d:
        score += 1
        reasoning.append(f"🟢 Estocástico sobrevendido con cruce alcista (K={stoch_k:.1f})")
    elif stoch_k > 80 and stoch_k < stoch_d:
        score -= 1
        reasoning.append(f"🔴 Estocástico sobrecomprado con cruce bajista (K={stoch_k:.1f})")

    # ── Sentimiento de Noticias ───────────────────────
    if news_sentiment:
        ns = news_sentiment.get('score', 0)
        nl = news_sentiment.get('label', 'NEUTRAL')
        if ns > 0.5:
            score += 2
            reasoning.append(f"🟢 Noticias muy alcistas: {nl} ({news_sentiment['bull_count']} positivas)")
        elif ns > 0.2:
            score += 1
            reasoning.append(f"🟢 Noticias alcistas: {nl}")
        elif ns < -0.5:
            score -= 2
            reasoning.append(f"🔴 Noticias muy bajistas: {nl} ({news_sentiment['bear_count']} negativas)")
        elif ns < -0.2:
            score -= 1
            reasoning.append(f"🔴 Noticias bajistas: {nl}")

    # ── Advertencias de Riesgo ────────────────────────
    if volatility_pct > 2.0:
        warnings.append(f"⚠️ VOLATILIDAD MUY ALTA ({volatility_pct:.1f}%) — Reducir tamaño de posición")
    elif volatility_pct > 1.2:
        warnings.append(f"⚠️ Volatilidad elevada ({volatility_pct:.1f}%) — Use stops ajustados")

    if abs(analysis['price_change_pct']) > 1.5:
        direction = "SUBIDA" if analysis['price_change_pct'] > 0 else "CAÍDA"
        warnings.append(f"⚠️ {direction} brusca ({analysis['price_change_pct']:.2f}%) — Espere consolidación")

    # ── Determinar Señal Final ─────────────────────────
    # Normalizar score a rango -10/+10
    max_possible = 15
    confidence = min(abs(score) / max_possible * 100, 100)

    if score >= 8:
        signal = 'COMPRA FUERTE'
        signal_emoji = '⬆️⬆️⬆️'
        signal_color = '🟢🟢'
    elif score >= 4:
        signal = 'COMPRA'
        signal_emoji = '⬆️⬆️'
        signal_color = '🟢'
    elif score >= 2:
        signal = 'COMPRA DÉBIL'
        signal_emoji = '⬆️'
        signal_color = '🟡'
    elif score <= -8:
        signal = 'VENTA FUERTE'
        signal_emoji = '⬇️⬇️⬇️'
        signal_color = '🔴🔴'
    elif score <= -4:
        signal = 'VENTA'
        signal_emoji = '⬇️⬇️'
        signal_color = '🔴'
    elif score <= -2:
        signal = 'VENTA DÉBIL'
        signal_emoji = '⬇️'
        signal_color = '🟠'
    else:
        signal = 'NEUTRAL / ESPERAR'
        signal_emoji = '⏸️'
        signal_color = '⚪'

    # ── Stop Loss y Take Profit ───────────────────────
    sl_distance = atr * 1.5
    tp1_distance = atr * 2.0
    tp2_distance = atr * 3.5

    if 'COMPRA' in signal:
        sl = price - sl_distance
        tp1 = price + tp1_distance
        tp2 = price + tp2_distance
    elif 'VENTA' in signal:
        sl = price + sl_distance
        tp1 = price - tp1_distance
        tp2 = price - tp2_distance
    else:
        sl = price - sl_distance
        tp1 = price + tp1_distance
        tp2 = price + tp2_distance

    risk_reward = tp1_distance / sl_distance if sl_distance > 0 else 0

    return {
        'signal': signal,
        'signal_emoji': signal_emoji,
        'signal_color': signal_color,
        'score': score,
        'confidence': confidence,
        'reasoning': reasoning,
        'warnings': warnings,
        'stop_loss': sl,
        'take_profit_1': tp1,
        'take_profit_2': tp2,
        'risk_reward': risk_reward,
        'atr': atr,
    }


def get_risk_level(analysis: dict) -> dict:
    """Evalúa el nivel de riesgo general del mercado"""
    vol = analysis.get('volatility_pct', 0)
    change_pct = abs(analysis.get('price_change_pct', 0))

    if vol > 2.5 or change_pct > 2.0:
        level = 'MUY ALTO'
        emoji = '🔴🔴'
        advice = 'Reducir tamaño de posición al 25-50%'
    elif vol > 1.5 or change_pct > 1.0:
        level = 'ALTO'
        emoji = '🔴'
        advice = 'Usar stops más ajustados, posición reducida'
    elif vol > 0.8 or change_pct > 0.5:
        level = 'MEDIO'
        emoji = '🟡'
        advice = 'Gestión de riesgo estándar'
    else:
        level = 'BAJO'
        emoji = '🟢'
        advice = 'Condiciones normales, puede operar con tamaño normal'

    return {
        'level': level,
        'emoji': emoji,
        'advice': advice,
        'volatility_pct': vol,
        'change_pct': change_pct,
    }
