"""Daily morning brief for Kobi on Telegram (Mon–Fri, 09:00 Israel time).

Reads the JSON files of nidam-markets (https://nditzik.github.io/nidam-markets),
builds a short Hebrew brief, runs the virtual portfolio and sends it with the
same Telethon setup as summarizer.py.

Usage:
  python morning_brief.py                 # scheduled run: sends only at 09:xx Israel, once a day
  python morning_brief.py --test          # print the message, send nothing, save nothing
  python morning_brief.py --send-now      # manual send: ignores the hour, still once a day
  BRIEF_DATA_DIR=/path/to/nidam-markets/data python morning_brief.py --test
"""
import argparse
import asyncio
import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

load_dotenv()

IL = ZoneInfo('Asia/Jerusalem')
SITE_DATA = 'https://nditzik.github.io/nidam-markets/data'
DATA_DIR = os.getenv('BRIEF_DATA_DIR', '').strip()
HERE = os.path.dirname(os.path.abspath(__file__))
PORTFOLIO_FILE = os.path.join(HERE, 'portfolio.json')
STATE_FILE = os.path.join(HERE, 'brief_state.json')
MODEL = 'claude-opus-4-8'        # Saturday summary comic (once a week)
DAILY_MODEL = 'claude-sonnet-5-5'  # morning and after-open briefs: cheaper, enough for these short texts
DAILY_EFFORT = {'effort': 'low'}   # short, fact-bound writing; keeps thinking (and cost) small


def first_text(response):
    """The text of a reply (Sonnet 5.5 can put a thinking block first)."""
    return next((b.text for b in response.content if b.type == 'text'), '').strip()
KOBI = '+972504501509'     # same recipient as summarizer.py
ITZIK = '+972503121948'    # Itzik Nidam
RECIPIENTS = [KOBI]  # Itzik removed on request (6.12.2026); ITZIK kept for one-off sends

START_CASH = 10_000.0
POSITION_SIZE = 1_000.0
MAX_POSITIONS = 10
MAX_HOLD_DAYS = 20
SEND_UNTIL_HOUR = 16   # latest hour (Israel) a late scheduled run may still send

DAY_NAMES = ['שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שבת', 'ראשון']

# Hebrew names for large companies that show up in todayBig. Anything not here
# falls back to a cleaned-up English name.
HE_NAMES = {
    'AAPL': 'אפל', 'MSFT': 'מיקרוסופט', 'NVDA': 'אנבידיה', 'GOOGL': 'אלפבית (גוגל)', 'GOOG': 'אלפבית (גוגל)',
    'AMZN': 'אמזון', 'META': 'מטא', 'TSLA': 'טסלה', 'AVGO': 'ברודקום', 'BRK.A': 'ברקשייר האת\'ווי',
    'BRK.B': 'ברקשייר האת\'ווי', 'LLY': 'אלי לילי', 'JPM': 'ג\'יי.פי מורגן', 'V': 'ויזה', 'MA': 'מאסטרקארד',
    'XOM': 'אקסון מוביל', 'CVX': 'שברון', 'UNH': 'יונייטדהלת\'', 'JNJ': 'ג\'ונסון אנד ג\'ונסון',
    'WMT': 'וולמארט', 'PG': 'פרוקטר אנד גמבל', 'HD': 'הום דיפו', 'COST': 'קוסטקו', 'ORCL': 'אורקל',
    'ABBV': 'אבווי', 'MRK': 'מרק', 'PFE': 'פייזר', 'KO': 'קוקה-קולה', 'PEP': 'פפסיקו', 'BAC': 'בנק אוף אמריקה',
    'WFC': 'וולס פארגו', 'C': 'סיטיגרופ', 'GS': 'גולדמן זאקס', 'MS': 'מורגן סטנלי', 'BLK': 'בלאקרוק',
    'AXP': 'אמריקן אקספרס', 'SCHW': 'שוואב', 'NFLX': 'נטפליקס', 'DIS': 'דיסני', 'CMCSA': 'קומקאסט',
    'T': 'AT&T', 'VZ': 'וריזון', 'TMUS': 'טי-מובייל', 'AMD': 'AMD', 'INTC': 'אינטל', 'QCOM': 'קוואלקום',
    'TXN': 'טקסס אינסטרומנטס', 'MU': 'מיקרון', 'AMAT': 'אפלייד מטיריאלס', 'LRCX': 'לאם ריסרץ\'',
    'KLAC': 'KLA', 'ADI': 'אנלוג דיבייסס', 'ARM': 'ARM', 'TSM': 'TSMC', 'ASML': 'ASML', 'CSCO': 'סיסקו',
    'IBM': 'IBM', 'CRM': 'סיילספורס', 'ADBE': 'אדובי', 'NOW': 'סרוויס נאו', 'INTU': 'אינטואיט',
    'PLTR': 'פלנטיר', 'SHOP': 'שופיפיי', 'UBER': 'אובר', 'ABNB': 'Airbnb', 'PYPL': 'פייפאל',
    'SNOW': 'סנופלייק', 'CRWD': 'קראודסטרייק', 'PANW': 'פאלו אלטו', 'CHKP': 'צ\'ק פוינט', 'WIX': 'וויקס',
    'MBLY': 'מובילאיי', 'TEVA': 'טבע', 'NICE': 'נייס', 'CYBR': 'סייברארק', 'MNDY': 'מאנדיי', 'ESLT': 'אלביט מערכות',
    'TSEM': 'טאואר', 'ANET': 'אריסטה', 'DELL': 'דל', 'HPQ': 'HP', 'SBUX': 'סטארבקס', 'MCD': 'מקדונלד\'ס',
    'NKE': 'נייקי', 'BA': 'בואינג', 'LMT': 'לוקהיד מרטין', 'RTX': 'RTX (רייתיאון)', 'NOC': 'נורת\'רופ גראמן',
    'GD': 'ג\'נרל דיינמיקס', 'GE': 'GE אאירוספייס', 'CAT': 'קטרפילר', 'DE': 'דיר', 'HON': 'האניוול',
    'UPS': 'UPS', 'FDX': 'פדקס', 'MMM': '3M', 'F': 'פורד', 'GM': 'ג\'נרל מוטורס', 'AZN': 'אסטרהזניקה',
    'NVO': 'נובו נורדיסק', 'BMY': 'בריסטול מאיירס', 'AMGN': 'אמג\'ן', 'GILD': 'גיליאד', 'REGN': 'רג\'נרון',
    'VRTX': 'ורטקס', 'MRNA': 'מודרנה', 'ABT': 'אבוט', 'TMO': 'תרמו פישר', 'DHR': 'דנאהר', 'ISRG': 'אינטואיטיב סרג\'יקל',
    'MDT': 'מדטרוניק', 'SYK': 'סטרייקר', 'CVS': 'CVS', 'CI': 'סיגנה', 'ELV': 'אלבנס', 'HUM': 'יומנה',
    'BP': 'BP', 'SHEL': 'של', 'COP': 'קונוקו פיליפס', 'OXY': 'אוקסידנטל', 'SLB': 'שלומברז\'ה',
    'MNST': 'מונסטר', 'MDLZ': 'מונדלז', 'CL': 'קולגייט', 'PM': 'פיליפ מוריס', 'MO': 'אלטריה', 'KHC': 'קראפט היינץ',
    'MAR': 'מריוט', 'BKNG': 'בוקינג', 'SPOT': 'ספוטיפיי', 'ROKU': 'רוקו', 'EL': 'אסתי לאודר', 'SONY': 'סוני',
    'TM': 'טויוטה', 'BABA': 'עליבאבא', 'PDD': 'PDD (טמו)', 'JD': 'JD.com', 'NEE': 'נקסטרה אנרג\'י',
    'DUK': 'דיוק אנרג\'י', 'SO': 'סאות\'רן', 'D': 'דומיניון אנרג\'י', 'EXC': 'אקסלון', 'AMT': 'אמריקן טאוור',
    'PLD': 'פרולוג\'יס', 'O': 'ריאלטי אינקם', 'LIN': 'לינדה', 'SPGI': 'S&P גלובל', 'ICE': 'ICE', 'CME': 'CME',
    'COIN': 'קוינבייס', 'HOOD': 'רובינהוד', 'MSTR': 'מייקרוסטרטג\'י', 'SMCI': 'סופר מיקרו', 'ON': 'און סמיקונדקטור',
    'MRVL': 'מארוול', 'CCJ': 'קמקו', 'KVUE': 'קנוויו', 'CHD': 'צ\'רץ\' אנד דוויט', 'ETN': 'איטון',
    'MPC': 'מרתון פטרוליום', 'IT': 'גרטנר', 'GDRX': 'GoodRx', 'EMBJ': 'אמבראר', 'OMER': 'Omeros',
    'PSX': 'פיליפס 66', 'PAYO': 'פיוניר', 'ADP': 'ADP', 'UNH': 'יונייטדהלת\'', 'DE': 'דיר', 'DXC': 'DXC',
    'WMG': 'וורנר מיוזיק', 'FRO': 'פרונטליין', 'VLTO': 'ורלטו', 'NWSA': 'ניוז קורפ', 'WMB': 'ויליאמס', 'FANG': 'דיימונדבק', 'CNI': 'הרכבת הקנדית', 'RYAAY': 'ריינאייר',
}

NAME_SUFFIXES = re.compile(
    r'(,?\s+(Inc\.?|Incorporated|Corporation|Corp\.?|Company|Co\.?|Holdings?|PLC|plc|Ltd\.?|Limited|'
    r'N\.V\.|S\.A\.|SE|AG|Sponsored|ADR|Class [A-C]|Cl [A-C]|Common Stock|Group Inc\.?))+\s*$',
    re.I)


def company_name(sym, name=''):
    if sym in HE_NAMES:
        return HE_NAMES[sym]
    n = (name or '').strip()
    prev = None
    while n and n != prev:
        prev = n
        n = NAME_SUFFIXES.sub('', n).strip(' ,')
    if n.isupper() and len(n) > 4:
        n = n.title()  # 'TRUIST FINANCIAL' -> 'Truist Financial'
    return n or sym


# ---------- data loading ----------

def load_json(name):
    """Returns (data, None) or (None, reason). Never raises."""
    try:
        if DATA_DIR:
            with open(os.path.join(DATA_DIR, name), encoding='utf-8') as f:
                return json.load(f), None
        r = requests.get(f'{SITE_DATA}/{name}', timeout=20)
        if r.status_code != 200:
            return None, f'HTTP {r.status_code}'
        return r.json(), None
    except FileNotFoundError:
        return None, 'הקובץ חסר'
    except Exception as e:  # network / bad json
        return None, f'{type(e).__name__}'


def load_site_text(path):
    """A text file the site serves by its path from the site root (e.g.
    'data/briefings/afternoon.html'), or None."""
    try:
        if DATA_DIR:
            with open(os.path.join(os.path.dirname(DATA_DIR.rstrip('/')), path), encoding='utf-8') as f:
                return f.read()
        r = requests.get(f"{SITE_DATA.rsplit('/data', 1)[0]}/{path}", timeout=20)
        return r.text if r.status_code == 200 else None
    except Exception:
        return None


def html_to_text(html_text):
    import html as html_lib
    t = re.sub(r'<(script|style).*?</\1>', ' ', html_text or '', flags=re.S | re.I)
    t = html_lib.unescape(re.sub(r'<[^>]+>', ' ', t))
    return re.sub(r'\s+', ' ', t).strip()


_bars_cache = {}


def load_bars(sym):
    """[(date_str, close), ...] sorted, or None."""
    if sym not in _bars_cache:
        data, _ = load_json(f'bars/{sym}.json')
        bars = None
        if isinstance(data, dict) and data.get('bars'):
            bars = sorted((b[0], float(b[4])) for b in data['bars'] if b and b[4] is not None)
        _bars_cache[sym] = bars
    return _bars_cache[sym]


def parse_updated(meta):
    """'30/10/2026 12:31' (Israel time) -> aware datetime or None."""
    try:
        return datetime.strptime(meta['updatedAt'], '%d/%m/%Y %H:%M').replace(tzinfo=IL)
    except Exception:
        return None


def prev_weekday(d):
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


# ---------- formatting helpers ----------

def pct(x, digits=2):
    if x is None:
        return '—'
    return f'{x:+.{digits}f}%'.replace('+-', '-')


def money(x):
    return f'${x:,.0f}'


def short_date(iso):
    d = date.fromisoformat(iso)
    return f'{d.day}.{d.month}'


def with_lrm(s):
    # Keeps "+1.2%" / tickers from flipping inside RTL lines in Telegram.
    return f'‎{s}‎'


# ---------- section 2: market ----------

NUM_RE = re.compile(r'\d+(?:[.,]\d+)*')


def numbers_in(text):
    return {n.replace(',', '') for n in NUM_RE.findall(text or '')}


def llm_market_sentences(analysis, facts_text, session_word='אתמול'):
    """2–3 Hebrew sentences from the daily analysis. Returns None on any failure
    or if the model wrote a number that is not in the source material."""
    key = os.getenv('ANTHROPIC_API_KEY', '').strip()
    if not key:
        return None
    source = '\n'.join([
        f"כותרת: {analysis.get('headline', '')}",
        f"תקציר: {analysis.get('tldr', '')}",
        f"שורה תחתונה: {analysis.get('bottomline', '')}",
        f"מה לבדוק: {analysis.get('watchFor', '')}",
        'נתונים:',
        facts_text,
    ])
    session_note = '' if session_word == 'אתמול' else \
        f'- יום המסחר האחרון היה {session_word}, לא אתמול: אל תכתוב "אתמול".'
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=key)
        response = client.messages.create(
            model=DAILY_MODEL,
            max_tokens=2000,
            output_config=DAILY_EFFORT,
            messages=[{
                'role': 'user',
                'content': f"""אתה כותב את פסקת השוק בבריף בוקר בטלגרם למשקיע פרטי.
כתוב משפט אחד עד שניים קצרים בעברית (עד 40 מילים): מה קרה {session_word} בוול סטריט ולמה, ומה זה אומר להיום. תכלס, בלי מליצות.
{session_note}

חוקים:
- התבסס אך ורק על החומר שלמטה. אל תוסיף עובדות, שמות או אירועים שלא מופיעים בו.
- אל תכתוב מספרים, אחוזים או רמות מחיר — הם מופיעים בשורות נפרדות מתחת לפסקה. כתוב במילים ("ירידה מתונה", "נפילה חדה").
- בלי כותרת, בלי תבליטים, בלי אימוג'י. רק המשפטים.

החומר:
{source}""",
            }],
        )
        text = first_text(response)
    except Exception as e:
        print(f'LLM failed: {type(e).__name__}: {e}')
        return None
    if session_word != 'אתמול':
        text = text.replace('אתמול', session_word)
    invented = numbers_in(text) - numbers_in(source) - {'500'}
    if invented:
        print(f'LLM output rejected, numbers not in source: {invented}')
        return None
    if len(text) > 400:
        print('LLM output rejected: too long')
        return None
    return text


def market_section(analysis, market, last_session, now, use_llm=True):
    lines = ['📉 **השוק**']
    notes = []

    ana_ok = isinstance(analysis, dict) and analysis.get('date') and (
        last_session is None or analysis['date'] >= last_session.isoformat())
    if analysis is not None and not ana_ok:
        notes.append(f"הניתוח היומי ישן ({analysis.get('date', '?')})")

    mkt_items = {}
    mkt_ok = False
    if isinstance(market, dict):
        upd = parse_updated(market.get('_meta', {}))
        mkt_ok = upd is not None and now - upd <= timedelta(hours=12)
        if mkt_ok:
            mkt_items = {it['key']: it for it in market.get('items', [])}
        else:
            notes.append(f"נתוני השוק ישנים (עודכנו {market.get('_meta', {}).get('updatedAt', '?')})")

    facts = []
    if mkt_items:
        spy, qqq, iwm = mkt_items.get('spy'), mkt_items.get('qqq'), mkt_items.get('iwm')
        es, nq, vix = mkt_items.get('es'), mkt_items.get('nq'), mkt_items.get('vix')
        y = []
        if spy:
            y.append(f"S&P {with_lrm(pct(spy.get('chg')))}")
        if qqq:
            y.append(f"נאסד\"ק {with_lrm(pct(qqq.get('chg')))}")
        if iwm:
            y.append(f"ראסל {with_lrm(pct(iwm.get('chg')))}")
        if y:
            when = ''
            if es and es.get('indexCloseDate'):
                d = date.fromisoformat(es['indexCloseDate'])
                when = f" (יום {DAY_NAMES[d.weekday()]})"
            facts.append(f'• בסגירה{when}: ' + ' · '.join(y))
        f = []
        if es:
            f.append(f"S&P {with_lrm(pct(es.get('overnight', es.get('chg'))))}")
        if nq:
            f.append(f"נאסד\"ק {with_lrm(pct(nq.get('overnight', nq.get('chg'))))}")
        vl = market.get('vixLight') or {}
        v = vl.get('vix') or (vix or {}).get('price')
        if v:
            light = {'green': '🟢', 'yellow': '🟡', 'red': '🔴'}.get(vl.get('state'), '')
            f.append(f'VIX {v:.1f} {light}'.strip())
        if f:
            facts.append('• הבוקר: חוזים ' + ' · '.join(f))

    if not ana_ok and not mkt_items:
        why = '; '.join(notes) or 'הקבצים לא נטענו'
        return lines + [f'⚠️ אין נתוני שוק עדכניים ({why}) — החלק דולג.']

    prose = None
    if ana_ok:
        session_word = 'אתמול'
        if last_session and last_session != now.date() - timedelta(days=1):
            session_word = f'ביום {DAY_NAMES[last_session.weekday()]}'
        prose = llm_market_sentences(analysis, '\n'.join(facts), session_word) if use_llm else None
        if not prose:
            prose = analysis.get('headline') or analysis.get('tldr', '')
    if prose:
        lines.append(prose)
    lines += facts
    for n in notes:
        lines.append(f'⚠️ {n} — דילגתי עליו.')
    return lines


# ---------- section 3: earnings ----------

def earnings_section(earnings, today):
    if not isinstance(earnings, dict) or earnings.get('today') != today.isoformat():
        return []
    big = earnings.get('todayBig') or []
    if not big:
        return []
    when = {r.get('ticker'): r.get('when') for r in earnings.get('reporting') or []}
    tag = {'before': 'לפני', 'after': 'אחרי'}
    groups = {}
    for c in big:
        groups.setdefault(tag.get(when.get(c['ticker']), 'שעה לא ידועה'), []).append(c['ticker'])
    parts = [f'{label}: ' + ', '.join(groups[label]) for label in ['לפני', 'אחרי', 'שעה לא ידועה'] if label in groups]
    return ['🏢 **דוחות היום** · ' + ' · '.join(parts)]


# ---------- section 4: macro ----------

def econ_section(econ, now):
    lines = ['🏛 **מאקרו**']
    if not isinstance(econ, dict):
        return lines + ['⚠️ יומן המאקרו לא נטען — החלק דולג.']
    upd = parse_updated(econ.get('_meta', {}))
    if upd is None or now - upd > timedelta(hours=72):
        return lines + [f"⚠️ יומן המאקרו ישן (עודכן {econ.get('_meta', {}).get('updatedAt', '?')}) — החלק דולג."]
    events = []
    for e in econ.get('events') or []:
        try:
            t = datetime.fromisoformat(e['date']).replace(tzinfo=ZoneInfo('UTC')).astimezone(IL)
        except Exception:
            continue
        events.append((t, e))
    events.sort(key=lambda x: x[0])

    def fmt(e):
        return e.get('he', '') + (f" (צפי {e['forecast']})" if e.get('forecast') else '')

    todays = [(t, e) for t, e in events if t.date() == now.date()]
    if todays:
        for t, e in todays:
            lines.append(f"• {t:%H:%M} {fmt(e)}")
        return lines
    upcoming = [(t, e) for t, e in events if t > now]
    if upcoming:
        t0 = upcoming[0][0]
        same = [e for t, e in upcoming if t == t0]
        return [lines[0] + f" · היום אין · הבא: {DAY_NAMES[t0.weekday()]} {t0.day}.{t0.month} {t0:%H:%M} — "
                + ', '.join(fmt(e) for e in same)]
    return [lines[0] + ' · היום אין נתון מתוזמן']


# ---------- section 5: picks ----------

def picks_fresh(picks, today):
    return isinstance(picks, dict) and picks.get('date') and \
        date.fromisoformat(picks['date']) >= today - timedelta(days=5)


PICKS_SHOWN = 6


def picks_section(picks, today):
    lines = ['✦ **הנבחרות**']
    if not isinstance(picks, dict):
        return lines + ['⚠️ קובץ הנבחרות לא נטען — החלק דולג.']
    if not picks_fresh(picks, today):
        return lines + [f"⚠️ מהדורת הנבחרות ישנה ({picks.get('date', '?')}) — החלק דולג."]
    items = picks.get('picks') or []
    head = f"✦ **הנבחרות {short_date(picks['date'])}**"
    gate = picks.get('gate') or {}
    if gate.get('label'):
        dot = {'green': '🟢', 'yellow': '🟠', 'neutral': '🟠', 'red': '🔴'}.get(gate.get('state'), '')
        head += f" ({dot} {gate['label']})".replace('( ', '(')
    if not items:
        return [head + ': אין מניות שקיבלו אישור מחיר.']
    syms = [p['sym'] for p in items if not p.get('since')] + [p['sym'] for p in items if p.get('since')]
    shown = ', '.join(syms[:PICKS_SHOWN]) + (f' ועוד {len(syms) - PICKS_SHOWN}' if len(syms) > PICKS_SHOWN else '')
    return [f'{head}: {shown}']


def money_short(x):
    if x >= 1e6:
        return f'${x / 1e6:.1f}M'
    if x >= 1e3:
        return f'${x / 1e3:.0f}K'
    return f'${x:,.0f}'


def insider_section(ins, today):
    lines = ['🕵️ **רכישות פנים**']
    if not isinstance(ins, dict) or not ins.get('day'):
        return lines + ['⚠️ קובץ רכישות הפנים לא נטען — החלק דולג.']
    if date.fromisoformat(ins['day']) < today - timedelta(days=4):
        return lines + [f"⚠️ רכישות הפנים ישנות (דיווחי {short_date(ins['day'])}) — החלק דולג."]
    lines[0] += f" (דיווחי {short_date(ins['day'])})"
    sm = ins.get('summary') or {}
    if not sm.get('n'):
        return lines + ['לא דווחו רכישות של אנשי פנים.']
    parts = ['רכישה אחת' if sm['n'] == 1 else f"{sm['n']} רכישות"]
    if sm.get('total'):
        parts[0] += f" בסך {money_short(sm['total'])}"
    if sm.get('ceo'):
        parts.append(f"{sm['ceo']} מנכ\"לים" if sm['ceo'] > 1 else 'מנכ"ל אחד')
    if sm.get('clusters'):
        parts.append(f"אשכול: {', '.join(sm.get('clusterWho') or [])}")
    lines[0] += ': ' + ' · '.join(parts)
    tops, seen = [], set()
    for h in ins.get('highlights') or []:
        if h['t'] in seen:
            continue
        seen.add(h['t'])
        txt = re.split(r'[.,]\s', h.get('txt', ''), maxsplit=1)[0].rstrip('.')
        tops.append(f"{h['t']} {txt}")
        if len(tops) == 2:
            break
    if tops:
        lines.append('• ' + ' · '.join(tops))
    if ins.get('siteHits'):
        lines.append('✦ גם באתר: ' + ', '.join(ins['siteHits']))
    return lines


CANDIDATES_SHOWN = 5


def candidates_section(cands, picks, pf, earnings, today):
    """Top candidates from the site's candidates list that we neither hold nor
    already list as picks — ideas to check, not buys."""
    if not isinstance(cands, dict) or not cands.get('candidates') or not cands.get('date') \
            or date.fromisoformat(cands['date']) < today - timedelta(days=5):
        return []
    lines = []
    skip = {p['sym'] for p in (pf or {}).get('positions', [])}
    if isinstance(picks, dict):
        skip |= {p['sym'] for p in picks.get('picks') or []}
    window = (earnings or {}).get('window') or {} if isinstance(earnings, dict) else {}
    shown = 0
    for c in sorted(cands['candidates'], key=lambda c: c.get('rank') or 999):
        sym = c.get('symbol')
        if not sym or sym in skip or not c.get('entry'):
            continue
        s = sym
        rep_day = window.get(sym)
        if rep_day and today.isoformat() <= rep_day <= (today + timedelta(days=7)).isoformat():
            s += f" (⚠️ דוח {short_date(rep_day)})"
        lines.append(s)
        shown += 1
        if shown >= CANDIDATES_SHOWN:
            break
    if not shown:
        return []
    return ['🔍 **מועמדות לבדיקה:** ' + ', '.join(lines)]


# ---------- section 6: virtual portfolio ----------

def new_portfolio():
    return {
        'note': 'תיק וירטואלי — סימולציה בלבד, בלי כסף אמיתי',
        'start_cash': START_CASH,
        'start_date': None,
        'spy_start': None,
        'cash': START_CASH,
        'last_day': None,
        'positions': [],
        'closed': [],
    }


def editions_from_sources(picks, ledger):
    """[{date, symbols:[{sym, entry, stop, target}]}] — the ledger gives every
    edition (so missed days are caught up); picks.json adds targets and the
    buy zone for the edition it holds."""
    by_sym = {}
    if isinstance(picks, dict):
        by_sym = {p['sym']: p for p in picks.get('picks') or []}
    eds = []
    if isinstance(ledger, dict) and ledger.get('editions'):
        for e in ledger['editions']:
            syms = []
            for s in e.get('symbols') or []:
                p = by_sym.get(s['sym']) if isinstance(picks, dict) and picks.get('date') == e['date'] else None
                syms.append({
                    'sym': s['sym'],
                    'entry': (p or {}).get('entry') or s.get('entry') or (p or {}).get('price'),
                    'stop': (p or {}).get('stop') or s.get('stop'),
                    'target': (p or {}).get('target'),
                    'name': (p or {}).get('name') or '',
                })
            eds.append({'date': e['date'], 'symbols': syms})
    elif isinstance(picks, dict) and picks.get('date'):
        eds.append({'date': picks['date'], 'symbols': [
            {'sym': p['sym'], 'entry': p.get('entry') or p.get('price'), 'stop': p.get('stop'), 'target': p.get('target')}
            for p in picks.get('picks') or [] if not p.get('since')]})
    return sorted(eds, key=lambda e: e['date'])


def close_on(sym, day):
    bars = load_bars(sym)
    if not bars:
        return None
    for d, c in reversed(bars):
        if d == day:
            return c
        if d < day:
            return None
    return None


def last_close(sym):
    bars = load_bars(sym)
    return bars[-1][1] if bars else None


def run_portfolio(pf, editions, spy_days, upto=None):
    """Replays every trading day after pf['last_day'] (up to `upto`).
    Per day: sell on that day's close, then buy that day's edition at entry.
    Returns (bought, sold) lists for the message."""
    bought, sold = [], []
    if pf['last_day'] is None:
        if not editions:
            return bought, sold
        # First run: start with the latest edition.
        first = editions[-1]['date']
        pf['last_day'] = max([d for d in spy_days if d < first], default=None) or first
        pf['start_date'] = first
    days = [d for d in spy_days if d > pf['last_day'] and (upto is None or d <= upto)]
    for day in days:
        # sells
        keep = []
        for p in pf['positions']:
            c = close_on(p['sym'], day)
            if c is None or day <= p['bought']:
                keep.append(p)
                continue
            held = sum(1 for d in spy_days if p['bought'] < d <= day)
            reason = None
            if p.get('stop') and c < p['stop']:
                reason = 'סטופ'
            elif p.get('target') and c > p['target']:
                reason = 'יעד'
            elif held >= MAX_HOLD_DAYS:
                reason = f'{MAX_HOLD_DAYS} ימי מסחר'
            if reason:
                value = p['shares'] * c
                pf['cash'] += value
                rec = {**p, 'sold': day, 'exit': c, 'pnl': value - p['cost'],
                       'ret': (c / p['entry'] - 1) * 100, 'reason': reason, 'days': held}
                pf['closed'].append(rec)
                sold.append(rec)
            else:
                keep.append(p)
        pf['positions'] = keep
        # buys
        for ed in editions:
            if ed['date'] != day:
                continue
            for s in ed['symbols']:
                held_syms = {p['sym'] for p in pf['positions']}
                if s['sym'] in held_syms or not s.get('entry'):
                    continue
                if len(pf['positions']) >= MAX_POSITIONS or pf['cash'] < POSITION_SIZE - 1e-6:
                    bought.append({'sym': s['sym'], 'skipped': 'אין מזומן/מקום'})
                    continue
                pos = {'sym': s['sym'], 'name': s.get('name') or '', 'entry': s['entry'], 'stop': s.get('stop'), 'target': s.get('target'),
                       'shares': POSITION_SIZE / s['entry'], 'cost': POSITION_SIZE, 'bought': day, 'edition': ed['date']}
                pf['cash'] -= POSITION_SIZE
                pf['positions'].append(pos)
                bought.append(pos)
        pf['last_day'] = day
        if pf['spy_start'] is None and day >= (pf['start_date'] or day):
            pf['spy_start'] = close_on('SPY', day)
            pf['start_date'] = day
    return bought, sold


def portfolio_value(pf):
    total = pf['cash']
    for p in pf['positions']:
        c = last_close(p['sym'])
        total += p['shares'] * (c if c is not None else p['entry'])
    return total


def portfolio_section(pf, bought, sold, note=None, earlier_sold=None):
    lines = ['💼 **התיק**']
    if note:
        lines.append(f'⚠️ {note}')
    if pf.get('start_date') is None or pf.get('last_day') is None:
        return lines + ['התיק יתחיל ב-$10,000 עם מהדורת הנבחרות הראשונה שתיקרא.']
    value = portfolio_value(pf)
    lines[0] += f" {money(value)} ({with_lrm(pct((value / pf['start_cash'] - 1) * 100, 1))} מ-{short_date(pf['start_date'])})"
    spy_now = last_close('SPY')
    if pf.get('spy_start') and spy_now:
        lines[0] += f" · SPY {with_lrm(pct((spy_now / pf['spy_start'] - 1) * 100, 1))}"
    moves = []
    buys = [b for b in bought if not b.get('skipped')]
    if buys:
        moves.append('קנינו ' + ', '.join(b['sym'] for b in buys))
    for x in (earlier_sold or []) + sold:
        moves.append(f"מכרנו {x['sym']} {with_lrm(pct(x['ret'], 1))} ({x['reason']})")
    skipped = [b['sym'] for b in bought if b.get('skipped')]
    if skipped:
        moves.append(f"{len(skipped)} נבחרות לא נקנו (אין מזומן)")
    if moves:
        lines.append('• ' + ' · '.join(moves))
    if pf['positions']:
        held = []
        for p in pf['positions']:
            c = last_close(p['sym'])
            item = f"{p['sym']} {with_lrm(pct((c / p['entry'] - 1) * 100, 1))}" if c else p['sym']
            if c and p.get('stop') and 0 <= (c / p['stop'] - 1) * 100 < 3:
                item += ' ⚠️'
            held.append(item)
        lines.append('• ' + ', '.join(held))
    return lines


# ---------- assembly ----------

def build_brief(now, pf, use_llm=True):
    """Returns (message, pf_changed)."""
    today = now.date()
    analysis, _ = load_json('claude_analysis.json')
    market, _ = load_json('market.json')
    econ, _ = load_json('econ.json')
    earnings, _ = load_json('earnings.json')
    picks, _ = load_json('picks.json')
    ledger, _ = load_json('picks_ledger.json')
    insider, _ = load_json('insider_daily.json')
    cands, _ = load_json('candidates.json')

    spy = load_bars('SPY')
    last_session = None
    if spy and date.fromisoformat(spy[-1][0]) >= today - timedelta(days=6):
        last_session = date.fromisoformat(spy[-1][0])
    elif not spy:
        last_session = prev_weekday(today)

    sections = [
        [f'☀️ **הבריף של נידם · יום {DAY_NAMES[today.weekday()]} {today:%d.%m.%Y}**'],
        market_section(analysis, market, last_session, now, use_llm),
        earnings_section(earnings, today),
        econ_section(econ, now),
        picks_section(picks, today),
        insider_section(insider, today),
    ]

    pf_changed = False
    if not spy or last_session is None:
        sections.append(portfolio_section(pf, [], [], 'נתוני המחירים (bars) חסרים או ישנים — התיק לא עודכן היום.'))
    else:
        note = None
        if not (picks_fresh(picks, today) or isinstance(ledger, dict)):
            note = 'מהדורת הנבחרות חסרה או ישנה — רק מכירות נבדקו היום.'
            editions = []
        else:
            editions = editions_from_sources(picks if picks_fresh(picks, today) else None, ledger)
        bought, sold = run_portfolio(pf, editions, [d for d, _ in spy])
        pf_changed = True
        sections.append(portfolio_section(pf, bought, sold, note))

    sections.append(candidates_section(cands, picks, pf, earnings, today))
    sections.append(['nditzik.github.io/nidam-markets'])
    return '\n\n'.join('\n'.join(s) for s in sections if s), pf_changed


# ---------- afternoon brief (after the US open) ----------

AFTERNOON_FROM = (17, 30)   # earliest Israel time a scheduled afternoon run sends
AFTERNOON_UNTIL_HOUR = 21   # latest hour (Israel) a late scheduled run may still send
MOVERS_SHOWN = 3


BIG_MOVE_QQQ = 2.0   # |QQQ| % that makes a "big day": longer explanation
BIG_MOVE_SPY = 1.5


def afternoon_sources(now, movers):
    """What the site knows about why the market moves today: the latest
    breaking news, the afternoon investor briefing, the flash alert's evidence
    and the big names' moves. Returns (source_text, fallback_lines)."""
    parts, fallback = [], []
    pulse, _ = load_json('pulse.json')
    news = []
    if isinstance(pulse, dict):
        for it in pulse.get('items') or []:
            try:
                t = datetime.fromisoformat(it['dt']).astimezone(IL)
            except Exception:
                continue
            if now - t <= timedelta(hours=18) and t <= now + timedelta(minutes=5):
                news.append(f"{t:%H:%M} [{it.get('source', '')}] {it.get('text', '')}")
    if news:
        parts.append('מבזקים אחרונים (החדש ראשון):\n' + '\n'.join(news[:25]))
        noise = re.compile(r'\$MACRO|Fear & Greed|BID-TO-COVER|ACTUAL .*FORECAST', re.I)
        fallback = [n.split('] ', 1)[-1][:160] for n in news if not noise.search(n)][:4]
    brief, _ = load_json('briefing.json')
    if isinstance(brief, dict):
        aft = brief.get('afternoon') or {}
        if aft.get('dateLabel', '').startswith(now.strftime('%d/%m/%Y')):
            txt = html_to_text(load_site_text(aft['file'])) if aft.get('file') else ''
            parts.append('תדריך המשקיעים של אחר הצהריים:\n' + (txt[:3500] or ' · '.join(aft.get('headlines') or [])))
            heads = [re.sub(r'^\W+', '', h).strip() for h in aft.get('headlines') or []]
            if heads:
                fallback = [f"מתדריך הצהריים: {' · '.join(h for h in heads if h)}"] + fallback[:3]
    flash, _ = load_json('flash.json')
    if isinstance(flash, dict) and flash.get('date') == now.strftime('%d/%m/%Y'):
        ev = [x.get('text', '') for x in (flash.get('evidence') or {}).get('pulse') or []]
        parts.append(f"מבזק תנועה חדה ב-{flash.get('time')}: {flash.get('label')} {flash.get('pct')}% · " + ' | '.join(ev[:5]))
    wk, _ = load_json('weekend.json')
    if isinstance(wk, dict) and wk.get('items'):
        parts.append('מניות גדולות היום: ' + ', '.join(f"{i['label']} {i['chg']:+.2f}%" for i in wk['items'] if i.get('chg') is not None))
    if isinstance(movers, dict):
        act = movers.get('active') or []
        if act:
            parts.append('הכי נסחרות: ' + ', '.join(f"{x['symbol']} {x['chg']:+.2f}%" for x in act[:8]))
    return '\n\n'.join(parts), fallback


def afternoon_why(now, market, items, reac, movers, pf, use_llm=True):
    """'Why is this happening' + 'what it means', written by Claude only from the
    site's own material, longer on big days. Numbers the model writes must
    appear in that material. Falls back to the latest headlines."""
    spy = (items.get('spy') or {}).get('chg')
    qqq = (items.get('qqq') or {}).get('chg')
    big = (qqq is not None and abs(qqq) >= BIG_MOVE_QQQ) or (spy is not None and abs(spy) >= BIG_MOVE_SPY)
    source, fallback = afternoon_sources(now, movers)
    if not source:
        return None
    facts = []
    if items:
        facts.append('המדדים מאז הסגירה הקודמת: ' + ', '.join(
            f"{k.upper()} {items[k]['chg']:+.2f}%" for k in ('spy', 'qqq', 'iwm', 'vix') if k in items and items[k].get('chg') is not None))
        vl = (market or {}).get('vixLight') or {}
        if vl.get('spxOffHigh') is not None:
            facts.append(f"S&P מתחת לשיא 52 שבועות: {vl['spxOffHigh']}% · VIX {vl.get('vix')} · רמזור {vl.get('state')}")
    if reac:
        facts.append('תגובה לדוחות: ' + ', '.join(f"{r['ticker']} {r['chg']:+.2f}%" for r in reac[:6]))
    held = [f"{p['sym']} ({company_name(p['sym'], p.get('name'))})" for p in (pf or {}).get('positions', [])]
    if held:
        facts.append('המניות בתיק הווירטואלי שלנו (טיקר ושם החברה): ' + ', '.join(held))
    econ, _ = load_json('econ.json')
    if isinstance(econ, dict):
        cal = []
        for e in econ.get('events') or []:
            try:
                t = datetime.fromisoformat(e['date']).replace(tzinfo=ZoneInfo('UTC')).astimezone(IL)
            except Exception:
                continue
            if now.date() <= t.date() <= now.date() + timedelta(days=7):
                cal.append(f"יום {DAY_NAMES[t.weekday()]} {t.day}.{t.month} בשעה {t:%H:%M} (שעון ישראל): {e.get('he', '')}"
                           + (f", צפי {e['forecast']}" if e.get('forecast') else ''))
        if cal:
            facts.append('יומן המאקרו הרשמי (השעות הנכונות):\n' + '\n'.join(cal[:8]))
    material = '\n'.join(facts) + '\n\n' + source

    text = None
    key = os.getenv('ANTHROPIC_API_KEY', '').strip()
    if use_llm and key:
        length = ('יום של תנועה חדה: כתוב 4 עד 5 סעיפים ממוספרים תחת "למה זה קורה" (כל סעיף 1–2 משפטים, עם השמות והמספרים מהחומר), '
                  'ואחריהם 2 משפטים תחת "מה זה אומר".' if big else
                  'יום רגיל: כתוב 2 עד 3 סעיפים ממוספרים קצרים תחת "למה זה קורה", ומשפט אחד תחת "מה זה אומר".')
        prompt = f"""אתה האנליסט שכותב את "הבריף של נידם" שנשלח בטלגרם שעה אחרי פתיחת המסחר בוול סטריט, לשני משקיעים פרטיים.
המשימה: להסביר בעברית ברורה מה מניע את השוק היום ולמה, ומה המשמעות למשקיע.

{length}

חוקים:
- התבסס אך ורק על החומר שלמטה (מבזקים, תדריך, נתונים). אל תמציא סיבות, שמות, מספרים או ציטוטים. אם החומר לא מסביר משהו — אל תנחש.
- כל מספר שאתה כותב חייב להופיע בחומר כפי שהוא.
- ציין את מקור הטענה כשזה בית השקעות או בכיר (למשל "לפי UBS", "חברת הפד ...").
- שעות ותאריכים של נתונים ואירועים — רק מ"יומן המאקרו הרשמי" שבחומר, גם אם מקור אחר כותב שעה אחרת.
- אל תקשר טיקר לחברה אלא לפי השם שמופיע לצידו בחומר. המניות בתיק מופיעות עם שם החברה — השתמש רק בשם הזה.
- ב"מה זה אומר" — הערכה זהירה ומעשית (חשיפה, סטופים, מה לעקוב), לא המלצה על מניה מסוימת. אם רלוונטי, ציין אם מניות מהתיק שלנו חשופות לסקטור שנפגע.
- פורמט טלגרם: שורה "🔍 **למה זה קורה**", סעיפים ממוספרים, שורה ריקה, "🎯 **מה זה אומר**" ואחריה הטקסט. בלי כותרות נוספות, בלי הקדמה.
- עד 1,600 תווים.

החומר:
{material}"""
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=key)
            resp = client.messages.create(model=DAILY_MODEL, max_tokens=4000, output_config=DAILY_EFFORT,
                                          messages=[{'role': 'user', 'content': prompt}])
            text = first_text(resp)
        except Exception as e:
            print(f'LLM failed (afternoon): {type(e).__name__}: {e}')
            text = None
        if text:
            src_nums = numbers_in(material)
            bad = {n for n in numbers_in(text) - src_nums
                   if not any(m.startswith(n) for m in src_nums)} - {'500', '100', '2000', '10'}
            if bad:
                print(f'Afternoon explanation rejected, numbers not in source: {bad}')
                text = None
            elif len(text) > 2200:
                print('Afternoon explanation rejected: too long')
                text = None
    if text:
        return [text]
    if fallback:
        return ['🔍 **מה מניע את השוק** (מהמבזקים באתר)'] + [f'• {f}' for f in fallback]
    return None


def build_afternoon(now, pf, use_llm=True):
    """Short post-open update: indices, VIX, today's macro prints, reactions to
    earnings, the day's biggest movers, and any of our names among them."""
    today = now.date()
    market, _ = load_json('market.json')
    econ, _ = load_json('econ.json')
    earnings, _ = load_json('earnings.json')
    movers, _ = load_json('movers.json')
    picks, _ = load_json('picks.json')
    cands, _ = load_json('candidates.json')

    head = [f'🔔 **הבריף של נידם · אחרי הפתיחה · יום {DAY_NAMES[today.weekday()]} {today:%d.%m.%Y}**']

    # indices
    sec = ['📈 **השוק עכשיו**']
    items = {}
    if isinstance(market, dict):
        upd = parse_updated(market.get('_meta', {}))
        if upd is not None and timedelta(0) <= now - upd <= timedelta(minutes=45):
            items = {it['key']: it for it in market.get('items', [])}
            head[0] += f' · {upd:%H:%M}'
        else:
            sec.append(f"⚠️ נתוני השוק לא עדכניים (עודכנו {market.get('_meta', {}).get('updatedAt', '?')}) — החלק דולג.")
    else:
        sec.append('⚠️ נתוני השוק לא נטענו — החלק דולג.')
    if items:
        idx = [f"{label} {pct(items[k].get('chg'))}" for k, label in
               (('spy', 'S&P 500 (SPY)'), ('qqq', 'נאסד"ק 100 (QQQ)'), ('iwm', 'ראסל 2000 (IWM)')) if k in items]
        if idx:
            sec.append('• מאז הסגירה הקודמת: ' + ' · '.join(idx))
        vix = items.get('vix')
        vl = market.get('vixLight') or {}
        if vix:
            light = {'green': '🟢 ירוק', 'yellow': '🟡 צהוב', 'red': '🔴 אדום'}.get(vl.get('state'), '')
            sec.append(f"• VIX {vix['price']:.1f} ({pct(vix.get('chg'), 1)})" + (f' · רמזור {light}' if light else ''))
        rest = []
        if 'tnx' in items:
            rest.append(f"תשואת 10 שנים {items['tnx']['price']:.2f}%")
        rest += [f"{label} {pct(items[k].get('chg'))}" for k, label in
                 (('usdils', 'דולר/שקל'), ('brent', 'ברנט')) if k in items]
        if rest:
            sec.append('• ' + ' · '.join(rest))

    # macro printed today
    mac = []
    if isinstance(econ, dict):
        for e in econ.get('events') or []:
            try:
                t = datetime.fromisoformat(e['date']).replace(tzinfo=ZoneInfo('UTC')).astimezone(IL)
            except Exception:
                continue
            if t.date() == today and t <= now:
                s = f"• {t:%H:%M} {e.get('he', '')}: "
                s += f"יצא {e['actual']}" if e.get('actual') else 'עוד אין נתון בפועל'
                if e.get('forecast'):
                    s += f" מול צפי {e['forecast']}"
                s += {'good': ' ✅', 'bad': ' ❌', 'inline': ' (כצפוי)'}.get(e.get('surprise'), '')
                mac.append(s)
    macro = ['🏛 **מאקרו היום**'] + (mac or ['היום לא פורסמו נתונים מתוזמנים.'])

    # earnings reactions today
    reac = []
    if isinstance(earnings, dict):
        for d in (earnings.get('reactions') or {}).get('days') or []:
            for it in d.get('items') or []:
                if it.get('reactDate') == today.isoformat() and it.get('chg') is not None:
                    reac.append(it)
    reac.sort(key=lambda it: -abs(it['chg']))
    rx = ['🏢 **התגובה לדוחות**']
    if reac:
        for it in reac[:6]:
            name = company_name(it['ticker'], it.get('name'))
            who = it['ticker'] if name == it['ticker'] else f"{name} ({it['ticker']})"
            rx.append(f"• {who} {pct(it['chg'])}")
    else:
        rx.append('אין עדיין נתוני תגובה לדוחות של היום.')

    # movers + our names among them
    mv = ['🚀 **הבולטות היום**']
    ours = {p['sym']: 'בתיק' for p in (pf or {}).get('positions', [])}
    if isinstance(picks, dict):
        for p in picks.get('picks') or []:
            ours.setdefault(p['sym'], 'בנבחרות')
    if isinstance(cands, dict):
        for c in (cands.get('candidates') or [])[:CANDIDATES_SHOWN * 2]:
            if c.get('symbol'):
                ours.setdefault(c['symbol'], 'מועמדת')
    if isinstance(movers, dict) and (movers.get('_meta') or {}).get('session') == 'regular':
        g = movers.get('gainers') or []
        l = movers.get('losers') or []
        if g:
            mv.append('• עולות: ' + ', '.join(f"{x['symbol']} {pct(x['chg'], 1)}" for x in g[:MOVERS_SHOWN]))
        if l:
            mv.append('• יורדות: ' + ', '.join(f"{x['symbol']} {pct(x['chg'], 1)}" for x in l[:MOVERS_SHOWN]))
        hits = {}
        for x in g + l + (movers.get('active') or []):
            if x['symbol'] in ours:
                hits[x['symbol']] = x
        held = {p['sym']: p for p in (pf or {}).get('positions', [])}
        for sym, x in hits.items():
            line = f"✦ {sym} ({ours[sym]}) בין הבולטות: {pct(x['chg'], 1)}"
            p = held.get(sym)
            if p and x.get('price'):
                line += f" · ${x['price']:,.2f}"
                if p.get('stop'):
                    gap = (x['price'] / p['stop'] - 1) * 100
                    line += (f" · ⚠️ {gap:.1f}% מעל הסטופ (${p['stop']:,.2f})" if gap >= 0
                             else f" · ⚠️ מתחת לסטופ (${p['stop']:,.2f}) — תימכר אם תיסגר כך")
                if p.get('target') and x['price'] > p['target']:
                    line += f" · 🎯 מעל היעד (${p['target']:,.2f})"
            mv.append(line)
    else:
        mv.append('⚠️ רשימת הבולטות לא עדכנית — החלק דולג.')

    why = afternoon_why(now, market, items, reac, movers, pf, use_llm)

    nxt_brief = 'בסיכום השבועי מחר ב-12:15' if today.weekday() == 4 else 'בבריף של מחר ב-9:00'
    note = [f'מחירי המניות בתיק מתעדכנים רק אחרי הסגירה — המצב המלא {nxt_brief}.']
    sections = [head, sec] + ([why] if why else []) + [macro, rx, mv, note, ['nditzik.github.io/nidam-markets']]
    return '\n\n'.join('\n'.join(x) for x in sections)


# ---------- weekly summary (Saturday) ----------

WEEKLY_FROM = (12, 15)    # earliest Israel time a scheduled Saturday run sends
WEEKLY_UNTIL_HOUR = 20
TELEGRAM_LIMIT = 4000     # Telegram allows 4096 characters per message


def week_change(sym, week_start):
    """% change from the last close before `week_start` to the latest close."""
    bars = load_bars(sym)
    if not bars:
        return None, None
    before = [c for d, c in bars if d < week_start]
    if not before:
        return None, None
    return (bars[-1][1] / before[-1] - 1) * 100, bars[-1][0]


def day_change(sym):
    bars = load_bars(sym)
    if not bars or len(bars) < 2:
        return None
    return (bars[-1][1] / bars[-2][1] - 1) * 100


def build_weekly(now, pf):
    """Saturday: Friday's session + the week that ended + our portfolio at
    Friday's close + the week ahead. Text comes from the site's weekly.json
    (written by the site in Hebrew); numbers from bars/market. Returns
    (message, pf_changed)."""
    today = now.date()
    weekly, _ = load_json('weekly.json')
    market, _ = load_json('market.json')
    econ, _ = load_json('econ.json')
    ahead, _ = load_json('week_ahead.json')
    picks, _ = load_json('picks.json')
    ledger, _ = load_json('picks_ledger.json')

    friday = today - timedelta(days=(today.weekday() - 4) % 7)
    monday = friday - timedelta(days=4)
    fresh = isinstance(weekly, dict) and weekly.get('to') == friday.isoformat()
    days = (weekly or {}).get('days') or [] if fresh else []
    narr = (weekly or {}).get('narrative') or {} if fresh else {}

    head = [f'📅 **הבריף של נידם · סיכום שבוע · שבת {today:%d.%m.%Y}**']

    # Friday's session + the week, in numbers
    items = {it['key']: it for it in (market or {}).get('items', [])} if isinstance(market, dict) else {}
    fri, wk = [], []
    for sym, label in (('SPY', 'S&P'), ('QQQ', 'נאסד"ק'), ('IWM', 'ראסל')):
        bars = load_bars(sym)
        if bars and bars[-1][0] == friday.isoformat():
            fri.append(f'{label} {with_lrm(pct(day_change(sym)))}')
        ch, _ = week_change(sym, monday.isoformat())
        if ch is not None:
            wk.append(f'{label} {with_lrm(pct(ch))}')
    mkt = ['📊 **השוק**']
    if wk:
        mkt.append('• השבוע: ' + ' · '.join(wk))
    if fri:
        mkt.append('• שישי: ' + ' · '.join(fri))
    summ = (weekly or {}).get('summary') or {} if fresh else {}
    vix = items.get('vix')
    if summ.get('vixStart') and summ.get('vixEnd'):
        mkt.append(f"• VIX: {summ['vixStart']:.1f} ← {summ['vixEnd']:.1f}")
    elif vix:
        mkt.append(f"• VIX {vix['price']:.1f}")
    if narr.get('headline'):
        mkt.append(f"🎯 {narr['headline']}")
    if len(mkt) == 1:
        mkt.append('⚠️ נתוני השבוע לא נטענו.')

    # portfolio at Friday's close (the replay sells/buys Friday like a weekday run would)
    pf_changed = False
    spy = load_bars('SPY')
    if spy and spy[-1][0] == friday.isoformat():
        editions = editions_from_sources(picks if isinstance(picks, dict) and picks.get('date') == friday.isoformat() else None, ledger)
        bought, sold = run_portfolio(pf, editions, [d for d, _ in spy])
        pf_changed = True
        earlier = [c for c in pf.get('closed', []) if monday.isoformat() <= c.get('sold', '') <= friday.isoformat()
                   and c not in sold]
        port = portfolio_section(pf, bought, sold, earlier_sold=earlier)
    else:
        port = portfolio_section(pf, [], [], 'נתוני המחירים של שישי חסרים — התיק לא עודכן.')

    # week ahead: one line from the site + the next macro print
    nxt = ['🔭 **השבוע הבא**']
    if narr.get('nextWeek'):
        nxt.append(narr['nextWeek'])
    mac = econ_section(econ, now) if isinstance(econ, dict) else []
    if mac and '·' in mac[0]:
        nxt.append('• ' + mac[0].split('·', 1)[1].replace('היום אין · ', '').strip())

    secs = [head, mkt, port, nxt, ['nditzik.github.io/nidam-markets']]
    message = '\n\n'.join('\n'.join(x) for x in secs if x)
    if not fresh:
        message = message.replace(head[0], head[0] + '\n⚠️ סיכום השבוע מהאתר עוד לא עודכן — רק מספרים.', 1)
    return message, pf_changed


def read_json_file(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_json_file(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write('\n')


COMIC_FILE = os.path.join(HERE, 'brief_comic.png')


STORY_PLAN = {
    'weekly': ('סיכום השבוע', [
        ('📈', 'השוק בשבוע', 'שינוי המדדים בשבוע וביום שישי, ומשפט על אופי השבוע'),
        ('🦸', 'הגיבור', 'המניה/האירוע החיובי הבולט של השבוע ולמה'),
        ('🦹', 'הנבלים', 'האירועים/המניות השליליים הבולטים (נתון מאקרו, דוחות שאכזבו)'),
        ('😱', 'מדד הפחד', 'ה-VIX מאיפה לאן, ומה זה אומר'),
        ('💼', 'התיק שלנו', 'שווי ותשואה מול SPY, הכי טובות, הכי חלשות, קניות/מכירות'),
        ('🔭', 'מה הלאה', 'האירועים של השבוע הבא עם תאריכים, ושאלת המבחן'),
    ]),
    'morning': ('בוקר', [
        ('📈', 'אתמול בוול סטריט', 'המדדים בסגירה ומה הניע אותם'),
        ('🦸', 'הגיבור', 'החיובי הבולט אתמול או הבוקר'),
        ('🦹', 'הנבל', 'השלילי הבולט'),
        ('🌅', 'הבוקר', 'החוזים וה-VIX ומה זה אומר לפתיחה'),
        ('💼', 'התיק שלנו', 'שווי ותשואה מול SPY, קניות/מכירות, מניה קרובה לסטופ'),
        ('📅', 'מה היום', 'דוחות, נתוני מאקרו והנבחרות של היום'),
    ]),
    'afternoon': ('אחרי הפתיחה', [
        ('📈', 'השוק עכשיו', 'המדדים מאז הסגירה'),
        ('🦸', 'הגיבור', 'מה עולה ולמה'),
        ('🦹', 'הנבל', 'מה יורד ולמה'),
        ('😱', 'מדד הפחד', 'ה-VIX והרמזור'),
        ('🏢', 'דוחות ובולטות', 'התגובות לדוחות והמניות הבולטות'),
        ('🎯', 'מה זה אומר', 'השורה התחתונה למשקיע ולתיק שלנו'),
    ]),
}


STORY_BIG = {'weekly': ['🚀', '🏆', '💥', '📉', '', ''],
             'morning': ['📰', '🏆', '💥', '☕', '', ''],
             'afternoon': ['📊', '🏆', '💥', '😨', '', '']}


def story_panels(kind, message, extra=''):
    """Claude turns the brief into comic panels (hero, villains, ...). Every
    number must appear in the brief or the extra source. None on any failure."""
    key = os.getenv('ANTHROPIC_API_KEY', '').strip()
    if not key or kind not in STORY_PLAN:
        return None
    _, plan = STORY_PLAN[kind]
    spec = '\n'.join(f'{i + 1}. {e} "{t}" — {d}' for i, (e, t, d) in enumerate(plan))
    source = message + ('\n\nחומר רקע:\n' + extra if extra else '')
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=key)
        daily = kind != 'weekly'
        response = client.messages.create(
            model=DAILY_MODEL if daily else MODEL,
            max_tokens=5000 if daily else 2500,
            **({'output_config': DAILY_EFFORT} if daily else {}),
            messages=[{'role': 'user', 'content': f"""אתה כותב קומיקס של בריף שוק ההון למשקיעים פרטיים, בעברית פשוטה וקלילה.
כתוב 6 פאנלים לפי הסדר:
{spec}

לכל פאנל: 1–3 שורות קצרות (עד 75 תווים כל אחת) ו/או בועת דיבור אחת (עד 100 תווים), ואימוג'י גדול אחד שמתאים לתוכן.
אפשר להוסיף לפאנל אחד "badge" קצר (כמו "בום!" או "אאוץ'!") ביום של תנועה חדה.

חוקים:
- התבסס אך ורק על החומר שלמטה. כל מספר, אחוז, מחיר ותאריך חייב להופיע בחומר בדיוק כך. אל תמציא עובדות או שמות.
- אחוזים עם סימן: ‎+5.6% או ‎-2.7%.
- אם אין לפאנל חומר מתאים — כתוב בו משהו כללי קצר בלי מספרים, אל תמציא.

החזר JSON בלבד, בלי טקסט נוסף:
{{"panels":[{{"title":"...","emoji":"...","big":"...","lines":["..."],"bubble":"...","badge":""}}]}}

החומר:
{source}"""}],
        )
        text = first_text(response)
        text = text[text.find('{'):text.rfind('}') + 1]
        panels = json.loads(text)['panels']
    except Exception as e:
        print(f'Story comic LLM failed: {type(e).__name__}: {e}')
        return None
    allowed = numbers_in(source) | {'500', '100', '2000', '50', '10'}
    clean = []
    for i, p in enumerate(panels[:6]):
        emoji, title, _ = plan[i] if i < len(plan) else ('', p.get('title', ''), '')
        lines = [str(l)[:90] for l in (p.get('lines') or [])][:3]
        bubble = str(p.get('bubble') or '')[:120]
        badge = str(p.get('badge') or '')[:10]
        bad = numbers_in(' '.join(lines + [bubble, badge])) - allowed
        if bad:
            print(f'Story comic rejected, numbers not in source: {bad}')
            return None
        big = str(p.get('big') or '')[:4]
        if not big or big == emoji or big == p.get('emoji'):
            big = STORY_BIG[kind][i] if i < len(STORY_BIG[kind]) else ''
        clean.append({'title': title, 'emoji': emoji, 'big': big,
                      'lines': lines, 'bubble': bubble, 'badge': badge})
    return clean if len(clean) >= 4 else None


def make_comic(message, kind=None, extra='', subtitle=''):
    """The story comic (hero, villains, ...) when Claude can write it, else
    panels straight from the message (comic.py). None if neither works."""
    try:
        import comic
    except Exception as e:
        print(f'Comic unavailable: {e}')
        return None
    panels = story_panels(kind, message, extra) if kind else None
    if panels:
        print('Story comic panels:', json.dumps(panels, ensure_ascii=False))
        title = message.split('\n', 1)[0].replace('**', '').replace('📅', '🗞️').strip()
        if comic.render_story(title, subtitle, panels, COMIC_FILE):
            return COMIC_FILE
    return comic.render_comic(message, COMIC_FILE)


def weekly_extra():
    w, _ = load_json('weekly.json')
    if not isinstance(w, dict):
        return ''
    n = w.get('narrative') or {}
    parts = [d.get('headline', '') for d in w.get('days') or []]
    parts += [n.get(k, '') for k in ('lead', 'news', 'earnings', 'drivers', 'lookahead')]
    return '\n'.join(x for x in parts if x)


def morning_extra():
    a, _ = load_json('claude_analysis.json')
    if not isinstance(a, dict):
        return ''
    return '\n'.join(a.get(k, '') for k in ('headline', 'tldr', 'bottomline') if a.get(k))


async def send(message, recipients, image=None, comic_only=False):
    """Sends to each recipient; one failure doesn't stop the others.
    comic_only: send the comic picture alone (caption: the heading and the
    site link) and fall back to the text if the picture can't go out.
    Otherwise the text goes first and the picture, if any, follows.
    Returns {recipient: None | error}."""
    from telethon import TelegramClient, functions, types
    from telethon.sessions import StringSession
    session = os.getenv('TG_STRING_SESSION', '').strip()
    caption = message.split('\n', 1)[0] + '\nnditzik.github.io/nidam-markets'
    results = {}
    async with TelegramClient(StringSession(session) if session else 'session',
                              int(os.getenv('TG_API_ID')), os.getenv('TG_API_HASH')) as client:
        async def deliver(to, coro_fn):
            try:
                await coro_fn()
            except ValueError:
                # A phone number resolves only once it's a contact of the sending account.
                await client(functions.contacts.ImportContactsRequest([
                    types.InputPhoneContact(client_id=0, phone=to, first_name=to, last_name='')]))
                await coro_fn()

        for to in recipients:
            try:
                if image and comic_only:
                    try:
                        await deliver(to, lambda: client.send_file(to, image, caption=caption))
                        print(f'Comic sent to {to}.')
                    except Exception as e:
                        print(f'Comic to {to} failed ({type(e).__name__}: {e}); sending the text.')
                        await deliver(to, lambda: client.send_message(to, message))
                        print(f'Sent text to {to}.')
                else:
                    await deliver(to, lambda: client.send_message(to, message))
                    print(f'Sent to {to}.')
                    if image:
                        try:
                            await client.send_file(to, image)
                            print(f'Comic sent to {to}.')
                        except Exception as e:
                            print(f'Comic to {to} failed: {type(e).__name__}: {e}')
                results[to] = None
            except Exception as e:
                results[to] = f'{type(e).__name__}: {e}'
                print(f'FAILED to send to {to}: {results[to]}')
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--test', action='store_true', help='print only: no send, nothing saved')
    ap.add_argument('--send-now', action='store_true', help='ignore the 09:00 check (still once a day)')
    ap.add_argument('--resend-to', help="send today's brief again to one recipient only (portfolio not touched)")
    ap.add_argument('--custom', action='store_true',
                    help='send the text in $CUSTOM_TEXT to --resend-to (default Kobi); no brief, no state change')
    ap.add_argument('--afternoon', action='store_true', help='the post-open brief instead of the morning one')
    ap.add_argument('--weekly', action='store_true', help='the Saturday summary of Friday and the week')
    ap.add_argument('--fresh', action='store_true', help='with --resend-to: rebuild instead of resending the stored text')
    ap.add_argument('--now', help='override current time (ISO, Israel time) for testing')
    ap.add_argument('--no-llm', action='store_true')
    args = ap.parse_args()

    now = datetime.fromisoformat(args.now).replace(tzinfo=IL) if args.now else datetime.now(IL)
    state = read_json_file(STATE_FILE, {})
    today = now.date().isoformat()

    if args.custom:
        text = os.getenv('CUSTOM_TEXT', '').strip()
        if not text:
            print('CUSTOM_TEXT is empty; nothing to send.')
            return 1
        to = args.resend_to or KOBI
        img = os.getenv('CUSTOM_IMAGE', '').strip()
        img = os.path.join(HERE, img) if img else None
        if img and not os.path.isfile(img):
            print(f'Image not found: {img}')
            return 1
        if args.test:
            print(text)
            print(f'\n--- test mode: would send to {to} (image: {img}) ---')
            return
        results = asyncio.run(send(text, [to], img))
        return 1 if results[to] else None

    if args.weekly:
        if not args.test:
            if now.weekday() != 5:
                print(f'{now:%Y-%m-%d %H:%M} Israel — not Saturday, not sending the weekly summary.')
                return
            if not args.send_now and not ((now.hour, now.minute) >= WEEKLY_FROM and now.hour < WEEKLY_UNTIL_HOUR):
                print(f'{now:%Y-%m-%d %H:%M} Israel — outside the Saturday window, not sending.')
                return
            if state.get('last_sent_weekly') == today and not args.resend_to:
                print(f'Weekly summary already sent today ({today}).')
                return
        pf = read_json_file(PORTFOLIO_FILE, None) or new_portfolio()
        message, pf_changed = build_weekly(now, pf)
        fri = now.date() - timedelta(days=(now.weekday() - 4) % 7)
        mon = fri - timedelta(days=4)
        image = make_comic(message, 'weekly', weekly_extra(), f'שבוע {mon.day}.{mon.month}–{fri.day}.{fri.month}')
        if args.test:
            print(message)
            print(f'\n--- test mode: not sent, nothing saved ({len(message)} chars, comic: {image}) ---')
            return
        results = asyncio.run(send(message, [args.resend_to] if args.resend_to else RECIPIENTS, image, comic_only=True))
        if all(results.values()):
            print('Weekly summary not sent to anyone.')
            return 1
        print(f'Weekly summary sent ({len(message)} chars).')
        if not args.resend_to:
            if pf_changed:
                write_json_file(PORTFOLIO_FILE, pf)
            state['last_sent_weekly'] = today
            state['last_message_weekly'] = message
            write_json_file(STATE_FILE, state)
        return 1 if any(results.values()) else None

    if args.afternoon:
        if not args.test:
            if now.weekday() >= 5:
                print(f'{now:%Y-%m-%d %H:%M} Israel — weekend, not sending.')
                return
            if not args.send_now and not ((now.hour, now.minute) >= AFTERNOON_FROM and now.hour < AFTERNOON_UNTIL_HOUR):
                print(f'{now:%Y-%m-%d %H:%M} Israel — outside the afternoon window, not sending.')
                return
            if state.get('last_sent_afternoon') == today:
                print(f'Afternoon brief already sent today ({today}).')
                return
        message = build_afternoon(now, read_json_file(PORTFOLIO_FILE, None), use_llm=not args.no_llm)
        image = make_comic(message, None if args.no_llm else 'afternoon', '', f'{now:%H:%M} · שעה אחרי הפתיחה בוול סטריט')
        if args.test:
            print(message)
            print(f'\n--- test mode: not sent, nothing saved ({len(message)} chars, comic: {image}) ---')
            return
        results = asyncio.run(send(message, [args.resend_to] if args.resend_to else RECIPIENTS, image, comic_only=True))
        if all(results.values()):
            print('Afternoon brief not sent to anyone.')
            return 1
        print(f'Afternoon brief sent ({len(message)} chars).')
        if not args.resend_to:
            state['last_sent_afternoon'] = today
            state['last_message_afternoon'] = message
            write_json_file(STATE_FILE, state)
        return 1 if any(results.values()) else None

    if args.resend_to:
        message = state.get('last_message') if state.get('last_sent') == today and not args.fresh else None
        if not message:
            if state.get('last_sent') != today:
                print(f'No brief was sent today ({today}); nothing to resend.')
                return 1
            # Sent before last_message was stored: rebuild. If the portfolio started
            # today, replay it from scratch so the buys match the original message.
            pf = read_json_file(PORTFOLIO_FILE, None) or new_portfolio()
            if pf.get('start_date') and pf.get('closed') == [] and \
                    all(p['bought'] == pf['start_date'] for p in pf['positions']):
                pf = new_portfolio()
            message, _ = build_brief(now, pf, use_llm=not args.no_llm)
        if args.test:
            print(message)
            print(f'\n--- test mode: would resend to {args.resend_to} ---')
            return
        results = asyncio.run(send(message, [args.resend_to]))
        return 1 if results[args.resend_to] else None

    if not args.test:
        if now.weekday() >= 5:
            print(f'{now:%Y-%m-%d %H:%M} Israel — weekend, not sending.')
            return
        # GitHub runs scheduled jobs in this repo hours late, so a run any time
        # from 09:00 until SEND_UNTIL_HOUR sends (still once a day).
        if not args.send_now and not (9 <= now.hour < SEND_UNTIL_HOUR):
            print(f'{now:%Y-%m-%d %H:%M} Israel — outside 09:00–{SEND_UNTIL_HOUR}:00, not sending.')
            return
        if state.get('last_sent') == today:
            print(f'Already sent today ({state["last_sent"]}).')
            return

    pf = read_json_file(PORTFOLIO_FILE, None) or new_portfolio()
    message, pf_changed = build_brief(now, pf, use_llm=not args.no_llm)
    image = make_comic(message, None if args.no_llm else 'morning', morning_extra(), 'מה היה אתמול ומה מחכה היום')

    if args.test:
        print(message)
        print(f'\n--- test mode: not sent, nothing saved ({len(message)} chars, comic: {image}) ---')
        return

    results = asyncio.run(send(message, RECIPIENTS, image, comic_only=True))
    if all(results.values()):
        print('Brief not sent to anyone.')
        return 1
    print(f'Brief sent ({len(message)} chars).')
    # Save once anyone got it, so a retry doesn't double-send or double-trade.
    if pf_changed:
        write_json_file(PORTFOLIO_FILE, pf)
    state['last_sent'] = today
    state['last_message'] = message
    write_json_file(STATE_FILE, state)
    return 1 if any(results.values()) else None


if __name__ == '__main__':
    sys.exit(main())
