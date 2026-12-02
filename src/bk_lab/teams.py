"""Team name canonicalisation so events can be matched across sources.

Each source names teams differently (Pinnacle: "Los Angeles Clippers"; ESPN: "LAC"; Kalshi ticker: "LAC",
subtitle "Los Angeles C"; Polymarket: "Clippers"). We map all of them to one code per league.
Leagues without a table fall back to a normalised slug of the name (good enough to match within one source;
cross-source matching for those leagues needs aliases added here).
"""

from __future__ import annotations

import re
import unicodedata

# code: [aliases...]  (full name, nickname, city/short and the various abbreviations sources use)
NBA = {
    "ATL": ["Atlanta Hawks", "Hawks", "Atlanta"],
    "BOS": ["Boston Celtics", "Celtics", "Boston"],
    "BKN": ["Brooklyn Nets", "Nets", "Brooklyn", "BRK", "BKN"],
    "CHA": ["Charlotte Hornets", "Hornets", "Charlotte", "CHO"],
    "CHI": ["Chicago Bulls", "Bulls", "Chicago"],
    "CLE": ["Cleveland Cavaliers", "Cavaliers", "Cavs", "Cleveland"],
    "DAL": ["Dallas Mavericks", "Mavericks", "Mavs", "Dallas"],
    "DEN": ["Denver Nuggets", "Nuggets", "Denver"],
    "DET": ["Detroit Pistons", "Pistons", "Detroit"],
    "GSW": ["Golden State Warriors", "Warriors", "Golden State", "GS"],
    "HOU": ["Houston Rockets", "Rockets", "Houston"],
    "IND": ["Indiana Pacers", "Pacers", "Indiana"],
    "LAC": ["Los Angeles Clippers", "LA Clippers", "Clippers", "Los Angeles C"],
    "LAL": ["Los Angeles Lakers", "LA Lakers", "Lakers", "Los Angeles L"],
    "MEM": ["Memphis Grizzlies", "Grizzlies", "Memphis"],
    "MIA": ["Miami Heat", "Heat", "Miami"],
    "MIL": ["Milwaukee Bucks", "Bucks", "Milwaukee"],
    "MIN": ["Minnesota Timberwolves", "Timberwolves", "Wolves", "Minnesota"],
    "NOP": ["New Orleans Pelicans", "Pelicans", "New Orleans", "NO", "NOR"],
    "NYK": ["New York Knicks", "Knicks", "New York", "NY"],
    "OKC": ["Oklahoma City Thunder", "Thunder", "Oklahoma City"],
    "ORL": ["Orlando Magic", "Magic", "Orlando"],
    "PHI": ["Philadelphia 76ers", "76ers", "Sixers", "Philadelphia"],
    "PHX": ["Phoenix Suns", "Suns", "Phoenix", "PHO"],
    "POR": ["Portland Trail Blazers", "Trail Blazers", "Blazers", "Portland"],
    "SAC": ["Sacramento Kings", "Kings", "Sacramento"],
    "SAS": ["San Antonio Spurs", "Spurs", "San Antonio", "SA"],
    "TOR": ["Toronto Raptors", "Raptors", "Toronto"],
    "UTA": ["Utah Jazz", "Jazz", "Utah", "UTAH"],
    "WAS": ["Washington Wizards", "Wizards", "Washington", "WSH"],
}

NHL = {
    "ANA": ["Anaheim Ducks", "Ducks", "Anaheim"],
    "BOS": ["Boston Bruins", "Bruins", "Boston"],
    "BUF": ["Buffalo Sabres", "Sabres", "Buffalo"],
    "CGY": ["Calgary Flames", "Flames", "Calgary"],
    "CAR": ["Carolina Hurricanes", "Hurricanes", "Carolina"],
    "CHI": ["Chicago Blackhawks", "Blackhawks", "Chicago"],
    "COL": ["Colorado Avalanche", "Avalanche", "Colorado"],
    "CBJ": ["Columbus Blue Jackets", "Blue Jackets", "Columbus"],
    "DAL": ["Dallas Stars", "Stars", "Dallas"],
    "DET": ["Detroit Red Wings", "Red Wings", "Detroit"],
    "EDM": ["Edmonton Oilers", "Oilers", "Edmonton"],
    "FLA": ["Florida Panthers", "Panthers", "Florida"],
    "LAK": ["Los Angeles Kings", "Kings", "Los Angeles", "LA", "LA Kings"],
    "MIN": ["Minnesota Wild", "Wild", "Minnesota"],
    "MTL": ["Montreal Canadiens", "Montréal Canadiens", "Canadiens", "Montreal", "MON"],
    "NSH": ["Nashville Predators", "Predators", "Nashville"],
    "NJD": ["New Jersey Devils", "Devils", "New Jersey", "NJ"],
    "NYI": ["New York Islanders", "Islanders", "NY Islanders"],
    "NYR": ["New York Rangers", "Rangers", "NY Rangers"],
    "OTT": ["Ottawa Senators", "Senators", "Ottawa"],
    "PHI": ["Philadelphia Flyers", "Flyers", "Philadelphia"],
    "PIT": ["Pittsburgh Penguins", "Penguins", "Pittsburgh"],
    "SJS": ["San Jose Sharks", "Sharks", "San Jose", "SJ"],
    "SEA": ["Seattle Kraken", "Kraken", "Seattle"],
    "STL": ["St. Louis Blues", "St Louis Blues", "Blues", "St. Louis", "St Louis"],
    "TBL": ["Tampa Bay Lightning", "Lightning", "Tampa Bay", "TB"],
    "TOR": ["Toronto Maple Leafs", "Maple Leafs", "Toronto"],
    "UTA": ["Utah Mammoth", "Mammoth", "Utah Hockey Club", "Utah", "UTAH"],
    "VAN": ["Vancouver Canucks", "Canucks", "Vancouver"],
    "VGK": ["Vegas Golden Knights", "Golden Knights", "Vegas", "VEG"],
    "WSH": ["Washington Capitals", "Capitals", "Washington", "WAS"],
    "WPG": ["Winnipeg Jets", "Jets", "Winnipeg"],
}

TABLES = {"nba": NBA, "nhl": NHL}


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _index(table: dict[str, list[str]]) -> dict[str, str]:
    idx: dict[str, str] = {}
    for code, aliases in table.items():
        for a in [code, *aliases]:
            idx[slug(a)] = code
    return idx


_INDEXES = {lg: _index(t) for lg, t in TABLES.items()}


def canon(league: str, name: str | None) -> str | None:
    """Canonical team code for `name` in `league`; falls back to a slug when unknown."""
    if name is None:
        return None
    s = slug(name)
    idx = _INDEXES.get(league.lower())
    if idx is not None and s in idx:
        return idx[s]
    return s


def is_known(league: str, name: str) -> bool:
    idx = _INDEXES.get(league.lower())
    return idx is not None and slug(name) in idx
