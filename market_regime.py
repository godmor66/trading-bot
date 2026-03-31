"""
Detección del régimen que está dominando el mercado:
- Noticias fundamentales
- Cierre de sesión (fin de día)
- Cierre semanal (viernes)
- Cierre mensual (último día del mes)
- Rolado de futuros (vencimiento)
- Liquidez baja (fines de semana, asiático)
- Mercado técnico puro
- Movimiento institucional / squeeze
"""

from datetime import datetime, date
import calendar
import pytz
from config import COLOMBIA_TZ


# Eventos económicos de alto impacto (hora Colombia) - actualizables
# Formato: (mes, día, hora, descripción)
HIGH_IMPACT_EVENTS_COL = [
    # NFP primer viernes de cada mes a las 08:30 AM
    # Se detecta dinámicamente
]

# Fechas de vencimiento de futuros (aproximadas — tercer viernes del mes)
# Se calculan dinámicamente


def get_third_friday(year: int, month: int) -> date:
    """Calcula el tercer viernes del mes (vencimiento típico de futuros)"""
    c = calendar.monthcalendar(year, month)
    fridays = [week[4] for week in c if week[4] != 0]
    return date(year, month, fridays[2]) if len(fridays) >= 3 else date(year, month, fridays[-1])


def get_last_trading_day(year: int, month: int) -> date:
    """Último día hábil del mes"""
    last_day = calendar.monthrange(year, month)[1]
    d = date(year, month, last_day)
    # Retroceder si es fin de semana
    while d.weekday() >= 5:
        d = date(year, month, d.day - 1)
    return d


def get_first_friday(year: int, month: int) -> date:
    """Primer viernes del mes (NFP)"""
    c = calendar.monthcalendar(year, month)
    fridays = [week[4] for week in c if week[4] != 0]
    return date(year, month, fridays[0])


def detect_market_regime(analysis: dict, news_sentiment: dict, news_count: int) -> dict:
    """
    Detecta el régimen dominante del mercado en este momento.
    Devuelve una lista de regímenes activos con nivel de alerta.
    """
    now = datetime.now(COLOMBIA_TZ)
    today = now.date()
    hour = now.hour
    minute = now.minute
    weekday = now.weekday()   # 0=Lunes, 4=Viernes, 5=Sábado, 6=Domingo
    day = today.day
    month = today.month
    year = today.year

    regimes = []
    primary_regime = None

    price_change_pct = abs(analysis.get('price_change_pct', 0))
    volatility_pct = analysis.get('volatility_pct', 0)
    news_score = abs(news_sentiment.get('score', 0))

    # ── 1. FIN DE SEMANA ─────────────────────────────────────────────────────
    if weekday >= 5:
        regimes.append({
            'tipo': 'FIN DE SEMANA',
            'emoji': '🔴',
            'alerta': 'ALTA',
            'descripcion': 'Mercados con liquidez mínima. Spreads muy amplios.',
            'consejo': 'NO OPERAR — Riesgo de gaps y slippage extremo el lunes.',
            'icono': '🚫',
        })
        primary_regime = regimes[-1]

    # ── 2. CIERRE SEMANAL (Viernes tarde) ────────────────────────────────────
    elif weekday == 4 and hour >= 14:
        regimes.append({
            'tipo': 'CIERRE SEMANAL',
            'emoji': '🟠',
            'alerta': 'ALTA',
            'descripcion': f'Viernes {now.strftime("%I:%M %p")} — Institucionales cierran posiciones semanales.',
            'consejo': 'Evite abrir posiciones nuevas. Cierre las abiertas antes de las 4 PM.',
            'icono': '⚠️',
        })
        primary_regime = regimes[-1]

    # ── 3. CIERRE MENSUAL ────────────────────────────────────────────────────
    last_day = get_last_trading_day(year, month)
    if today == last_day and hour >= 13:
        regimes.append({
            'tipo': 'CIERRE MENSUAL',
            'emoji': '🟠',
            'alerta': 'ALTA',
            'descripcion': 'Último día hábil del mes. Fondos rebalancean portafolios.',
            'consejo': 'Alta volatilidad atípica. Señales técnicas pueden fallar.',
            'icono': '📅',
        })
        if not primary_regime:
            primary_regime = regimes[-1]

    # ── 4. ROLADO DE FUTUROS (3er viernes del mes) ───────────────────────────
    rollover_day = get_third_friday(year, month)
    days_to_rollover = (rollover_day - today).days
    if 0 <= days_to_rollover <= 2:
        regimes.append({
            'tipo': 'VENCIMIENTO DE FUTUROS',
            'emoji': '🟡',
            'alerta': 'MEDIA-ALTA',
            'descripcion': f'Rolado de futuros en {days_to_rollover} día(s). Volumen inusual posible.',
            'consejo': 'Verifique el contrato activo en MT5/XM. Considere rollar posiciones abiertas.',
            'icono': '🔄',
        })
        if not primary_regime:
            primary_regime = regimes[-1]

    # ── 5. NFP — Primer viernes del mes a las 8:30 AM ───────────────────────
    first_friday = get_first_friday(year, month)
    if today == first_friday and 8 <= hour <= 10:
        regimes.append({
            'tipo': 'NFP — NÓMINAS EE.UU.',
            'emoji': '🔴',
            'alerta': 'MUY ALTA',
            'descripcion': f'Publicación de Nóminas No Agrícolas (hora Colombia: 08:30 AM). Mayor evento del mes.',
            'consejo': 'NO OPERAR 30 min antes/después. Spreads se disparan. Stops pueden no ejecutarse.',
            'icono': '💥',
        })
        primary_regime = regimes[-1]

    # ── 6. CIERRE DE SESIÓN NUEVA YORK (4:30 - 5:30 PM Colombia) ────────────
    elif 16 <= hour <= 17 and weekday < 5:
        regimes.append({
            'tipo': 'CIERRE SESIÓN NY',
            'emoji': '🟡',
            'alerta': 'MEDIA',
            'descripcion': 'Cierre de la Bolsa de Nueva York. Hedge funds ajustan posiciones.',
            'consejo': 'Movimientos bruscos posibles al cierre. Reduzca tamaño de posición.',
            'icono': '🏛️',
        })
        if not primary_regime:
            primary_regime = regimes[-1]

    # ── 7. CIERRE DE SESIÓN Londres (11:30 AM - 12:30 PM Colombia) ──────────
    elif 11 <= hour <= 12 and weekday < 5:
        regimes.append({
            'tipo': 'CIERRE SESIÓN LONDRES',
            'emoji': '🟡',
            'alerta': 'MEDIA',
            'descripcion': 'Cierre de la Bolsa de Londres. Liquidez cayendo hacia sesión solo NY.',
            'consejo': 'Señales pueden volverse mixtas al reducirse liquidez europea.',
            'icono': '🇬🇧',
        })
        if not primary_regime:
            primary_regime = regimes[-1]

    # ── 8. SESIÓN ASIÁTICA (Baja liquidez) ───────────────────────────────────
    elif (hour >= 19 or hour < 3) and weekday < 5:
        regimes.append({
            'tipo': 'SESIÓN ASIÁTICA',
            'emoji': '🟡',
            'alerta': 'BAJA-MEDIA',
            'descripcion': 'Horario asiático. Liquidez reducida en Oro, Petróleo.',
            'consejo': 'Spreads más amplios. Movimientos más pequeños. Ideal solo para Plata.',
            'icono': '🌏',
        })
        if not primary_regime:
            primary_regime = regimes[-1]

    # ── 9. MERCADO DOMINADO POR NOTICIAS ────────────────────────────────────
    news_driven = (
        news_count >= 5 and
        news_score > 0.3 and
        price_change_pct > 0.4
    )
    if news_driven:
        direction = "ALCISTAS" if news_sentiment.get('score', 0) > 0 else "BAJISTAS"
        regimes.append({
            'tipo': 'MERCADO DOMINADO POR NOTICIAS',
            'emoji': '📰',
            'alerta': 'ALTA',
            'descripcion': f'{news_count} noticias recientes. Flujo {direction} empujando el precio.',
            'consejo': 'Los indicadores técnicos son menos confiables. Precio sigue el flujo de noticias.',
            'icono': '📰',
        })
        if not primary_regime:
            primary_regime = regimes[-1]

    # ── 10. MOVIMIENTO INSTITUCIONAL / SQUEEZE ───────────────────────────────
    if price_change_pct > 1.5 and volatility_pct > 1.5:
        regimes.append({
            'tipo': 'MOVIMIENTO INSTITUCIONAL',
            'emoji': '🔴',
            'alerta': 'MUY ALTA',
            'descripcion': f'Cambio {price_change_pct:.2f}% con volatilidad {volatility_pct:.2f}%. Posible squeeze o entrada de fondos.',
            'consejo': 'NO PERSIGA el movimiento. Espere retroceso o consolidación antes de entrar.',
            'icono': '🐋',
        })
        if not primary_regime:
            primary_regime = regimes[-1]

    # ── 11. VENTANA ÓPTIMA (si no hay otros regímenes de alerta alta) ────────
    if not regimes and 8 <= hour < 12 and weekday < 5:
        regimes.append({
            'tipo': 'VENTANA ÓPTIMA DE TRADING',
            'emoji': '🟢',
            'alerta': 'BAJA',
            'descripcion': 'Solapamiento Londres + Nueva York. Máxima liquidez y spreads mínimos.',
            'consejo': 'Condiciones ideales para operar. Señales técnicas más confiables.',
            'icono': '🔥',
        })
        primary_regime = regimes[-1]

    # ── 12. MERCADO TÉCNICO PURO (sin eventos especiales) ────────────────────
    if not regimes:
        regimes.append({
            'tipo': 'MERCADO TÉCNICO',
            'emoji': '🟢',
            'alerta': 'NORMAL',
            'descripcion': 'Sin eventos especiales. Mercado guiado por análisis técnico.',
            'consejo': 'Confíe en los indicadores técnicos. Gestión de riesgo estándar.',
            'icono': '📊',
        })
        primary_regime = regimes[-1]

    return {
        'regimes': regimes,
        'primary': primary_regime or regimes[0],
        'is_high_risk': any(r['alerta'] in ['ALTA', 'MUY ALTA'] for r in regimes),
        'news_driven': news_driven if 'news_driven' in dir() else False,
        'timestamp': now,
    }


def format_regime_block(regime_data: dict) -> str:
    """Formatea el bloque de régimen para el mensaje de Telegram"""
    primary = regime_data['primary']
    regimes = regime_data['regimes']

    lines = [
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "🎛️ *RÉGIMEN ACTUAL DEL MERCADO*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"{primary['icono']} *{primary['tipo']}*",
        f"{primary['emoji']} Alerta: *{primary['alerta']}*",
        f"_{primary['descripcion']}_",
        f"💡 {primary['consejo']}",
    ]

    # Regímenes adicionales
    additional = [r for r in regimes if r != primary]
    if additional:
        lines.append("\n⚡ *También activo:*")
        for r in additional[:2]:
            lines.append(f"  {r['icono']} {r['tipo']} — _{r['consejo']}_")

    return '\n'.join(lines)
