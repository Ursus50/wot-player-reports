"""Locale handling for the EU Player Support form. No browser or user state."""
import re
from urllib.parse import urlencode, urlsplit

from wot_drowning_report_status import SUPPORT_LANGUAGES, support_language


ORIGIN = "https://wargaming.net"
SIGN_IN = ORIGIN + "/id/signin/"
CATEGORY = "help/29691/29692/29698/29701/"

# WG's calendar abbreviations differ from the Windows and browser locale data.
MONTHS = {
    "cs": "led úno bře dub kvě čer čec srp zář říj lis pro",
    "de": "Jan Feb Mär Apr Mai Jun Jul Aug Sep Okt Nov Dez",
    "en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec",
    "es": "Ene Feb Mar Abr May Jun Jul Ago Sep Oct Nov Dic",
    "fr": "Jan Fév Mar Avr Mai Juin Juil Août Sep Oct Nov Déc",
    "hu": "Jan Febr Márc Ápr Máj Jún Júl Aug Szept Okt Nov Dec",
    "it": "Gen Feb Mar Apr Mag Giu Lug Ago Set Ott Nov Dic",
    "pl": "Sty Lut Mar Kwi Maj Cze Lip Sie Wrz Paź Lis Gru",
    "ru": "Янв Февр Март Апр Май Июнь Июль Авг Сент Окт Нояб Дек",
    "tr": "Oca Şub Mar Nis May Haz Tem Ağu Eyl Eki Kas Ara",
    "uk": "Січ Лют Бер Квіт Трав Чер Лип Серп Вер Жовт Лист Груд",
}


def calendar_month(header, language):
    match = re.fullmatch(r"\s*(\S+?)\.?\s+([0-9]{4})\s*", header)
    if not match:
        raise ValueError("Unexpected Support calendar header.")
    months = MONTHS[language].casefold().split()
    return int(match[2]), months.index(match[1].casefold()) + 1


def form_path(language):
    return f"/support/{support_language(language)}/products/wot/{CATEGORY}"


def form_url(language):
    # Use the same language preference as the portal's own language switcher.
    return ORIGIN + form_path(language) + "?redirect_lang=" + support_language(language)


def sign_in_url(language):
    return SIGN_IN + "?" + urlencode({"next": form_url(language)})


def portal_language(url, *, form_only=False):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != "wargaming.net":
        return None
    match = re.fullmatch(r"/support/([a-z]{2})/products/wot/(.*)", parts.path)
    if not match or match[1] not in SUPPORT_LANGUAGES:
        return None
    if form_only and match[2] != CATEGORY:
        return None
    return match[1]


COOKIE_PATHS = ("/id/signin/",) + tuple(form_path(code) for code in SUPPORT_LANGUAGES)
