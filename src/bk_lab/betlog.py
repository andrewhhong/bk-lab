"""Bet log: CSV import (from the operator's bet history drop in data/inbox/) and settlement math.

The CSV format of the operator's history isn't fixed yet, so columns are matched by common aliases
(case/space-insensitive). Unknown columns are folded into `notes`. Import is idempotent: rows with an
existing bet_id are skipped; when no id column exists a deterministic hash id is derived.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from bk_lab import odds
from bk_lab.ingest.base import parse_ts

ALIASES: dict[str, list[str]] = {
    "bet_id": ["bet_id", "id", "betid", "ticket", "ticket_id", "bet_ref", "reference"],
    "placed_at": ["placed_at", "placed", "date", "datetime", "time", "timestamp", "created_at", "bet_date"],
    "sport": ["sport"],
    "league": ["league", "competition"],
    "event": ["event", "game", "matchup", "fixture", "match"],
    "market": ["market", "bet_type_detail", "market_type", "type"],
    "selection": ["selection", "pick", "bet", "side", "wager_on", "description"],
    "line": ["line", "handicap", "points", "spread_total"],
    "price_taken": ["price_taken", "odds", "price", "american_odds", "decimal_odds", "odds_taken"],
    "stake": ["stake", "risk", "wager", "amount", "bet_amount", "units_risked"],
    "fair_prob_at_bet": ["fair_prob_at_bet", "fair_prob", "no_vig_prob"],
    "fair_source": ["fair_source"],
    "close_fair_prob": ["close_fair_prob"],
    "clv": ["clv"],
    "result": ["result", "status", "outcome", "settled", "grade"],
    "pnl": ["pnl", "profit", "net", "profit_loss", "p_l", "winnings_net"],
    "notes": ["notes", "note", "comment", "comments"],
    "book": ["book", "sportsbook"],
    "bet_type": ["bet_type", "wager_type", "kind"],
    "boost_pct": ["boost_pct", "boost", "boost_percent"],
    "strategy": ["strategy"],
}

RESULTS = {
    "win": "win", "won": "win", "w": "win", "winner": "win",
    "loss": "loss", "lost": "loss", "l": "loss", "lose": "loss", "loser": "loss",
    "push": "push", "p": "push", "tie": "push", "draw_push": "push",
    "void": "void", "cancelled": "void", "canceled": "void", "refund": "void", "refunded": "void",
    "pending": "pending", "open": "pending", "": "pending", "unsettled": "pending",
    "cashout": "cashout", "cashed out": "cashout", "cash out": "cashout",
}


def _norm(h: str) -> str:
    return h.strip().lower().replace(" ", "_").replace("-", "_").replace("/", "_")


def parse_price(raw: str) -> tuple[float, float]:
    """Return (decimal, american) from an American (+150/-110) or decimal (2.5) price string."""
    s = str(raw).strip().replace(",", "")
    if s.lower() in ("even", "evens", "ev"):
        return 2.0, 100.0
    x = float(s)
    if s.startswith(("+", "-")) or abs(x) >= 100:
        return odds.american_to_decimal(x), x
    if x > 1:
        return x, odds.decimal_to_american(x)
    raise ValueError(f"can't interpret price {raw!r}")


def normalize_result(raw: str | None) -> str:
    r = (raw or "").strip().lower()
    return RESULTS.get(r, r or "pending")


def settle_pnl(result: str, stake: float, decimal: float) -> float | None:
    """Profit/loss in dollars for a settled single bet; None when not computable (pending/cashout)."""
    if result == "win":
        return round(stake * (decimal - 1), 2)
    if result == "loss":
        return round(-stake, 2)
    if result in ("push", "void"):
        return 0.0
    return None


def _money(raw: str | None) -> float | None:
    if raw is None or str(raw).strip() == "":
        return None
    s = str(raw).strip().replace("$", "").replace(",", "")
    neg = s.startswith("(") and s.endswith(")")
    v = float(s.strip("()"))
    return -v if neg else v


def _pct(raw: str | None) -> float | None:
    if raw is None or str(raw).strip() == "":
        return None
    s = str(raw).strip()
    v = float(s.rstrip("%"))
    return v / 100 if s.endswith("%") or v > 1 else v


def _id(rec: dict) -> str:
    basis = "|".join(str(rec.get(k) or "") for k in ("placed_at", "event", "selection", "price_taken", "stake"))
    return "h_" + hashlib.sha1(basis.encode()).hexdigest()[:16]


@dataclass
class ImportReport:
    inserted: int = 0
    skipped_existing: int = 0
    errors: list[str] = field(default_factory=list)
    unmapped_columns: list[str] = field(default_factory=list)


def read_csv(path: Path) -> tuple[list[dict], list[str], list[str]]:
    """Parse a CSV into bet_log records. Returns (records, errors, unmapped_columns)."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        colmap: dict[str, str] = {}
        for h in headers:
            n = _norm(h)
            for field_, names in ALIASES.items():
                if n in names and field_ not in colmap.values():
                    colmap[h] = field_
                    break
        unmapped = [h for h in headers if h not in colmap]
        records, errors = [], []
        for i, row in enumerate(reader, start=2):
            try:
                rec: dict = {}
                for h, f_ in colmap.items():
                    rec[f_] = (row.get(h) or "").strip()
                extra = {h: row[h] for h in unmapped if row.get(h)}
                if extra:
                    rec["notes"] = "; ".join(filter(None, [rec.get("notes"), *(f"{k}={v}" for k, v in extra.items())]))
                if not rec.get("price_taken"):
                    raise ValueError("missing price")
                dec, am = parse_price(rec["price_taken"])
                rec["price_taken"], rec["price_american"] = dec, am
                rec["stake"] = _money(rec.get("stake"))
                rec["pnl"] = _money(rec.get("pnl"))
                rec["line"] = float(rec["line"]) if rec.get("line") not in (None, "") else None
                rec["boost_pct"] = _pct(rec.get("boost_pct"))
                for k in ("fair_prob_at_bet", "close_fair_prob", "clv"):
                    rec[k] = _pct(rec.get(k))
                rec["placed_at"] = parse_ts(rec["placed_at"]) if rec.get("placed_at") else None
                rec["result"] = normalize_result(rec.get("result"))
                if rec["pnl"] is None and rec["stake"] is not None:
                    rec["pnl"] = settle_pnl(rec["result"], rec["stake"], dec)
                rec["book"] = (rec.get("book") or "retail").lower()
                rec["bet_id"] = rec.get("bet_id") or _id(rec)
                records.append(rec)
            except (ValueError, TypeError) as e:
                errors.append(f"line {i}: {e}")
        return records, errors, unmapped


BET_COLS = ["bet_id", "placed_at", "sport", "league", "event", "market", "selection", "line", "price_taken",
            "price_american", "stake", "fair_prob_at_bet", "fair_source", "close_fair_prob", "clv", "result",
            "pnl", "notes", "book", "bet_type", "boost_pct", "strategy", "source_file", "imported_at"]


def import_csv(con, path: Path) -> ImportReport:
    records, errors, unmapped = read_csv(path)
    rep = ImportReport(errors=errors, unmapped_columns=unmapped)
    now = dt.datetime.now(dt.UTC)
    for rec in records:
        rec["source_file"], rec["imported_at"] = path.name, now
        exists = con.execute("SELECT 1 FROM bet_log WHERE bet_id = ?", [rec["bet_id"]]).fetchone()
        if exists:
            rep.skipped_existing += 1
            continue
        con.execute(f"INSERT INTO bet_log ({', '.join(BET_COLS)}) VALUES ({', '.join('?' * len(BET_COLS))})",
                    [rec.get(c) for c in BET_COLS])
        rep.inserted += 1
    return rep


# ---------------------------------------------------------------- structured parsing (for CLV linking)
_TOTAL_RE = re.compile(r"^(over|under|o|u)\s*(\d+(?:\.\d+)?)$", re.IGNORECASE)
_TEAM_LINE_RE = re.compile(r"^(.+?)\s+([+-]\d+(?:\.\d+)?|pk|pick'?em)$", re.IGNORECASE)
_ML_RE = re.compile(r"^(.+?)\s+(ml|moneyline|to win|win)$", re.IGNORECASE)
_PROP_RE = re.compile(r"^(.+?)\s+(over|under|o|u)\s*(\d+(?:\.\d+)?)\s+(points|pts|rebounds|reb|assists|ast|threes|3pm|"
                      r"3-pointers|pra|pts\+reb\+ast)$", re.IGNORECASE)
_PROP_STAT = {"points": "points", "pts": "points", "rebounds": "rebounds", "reb": "rebounds", "assists": "assists",
              "ast": "assists", "threes": "threes", "3pm": "threes", "3-pointers": "threes", "pra": "pra",
              "pts+reb+ast": "pra"}


@dataclass
class ParsedBet:
    market: str
    selection: str  # team code / over / under
    line: float | None = None
    participant: str | None = None
    period: str = "game"


def parse_selection(selection: str, league: str) -> ParsedBet | None:
    """Best-effort parse of free-text picks: 'DET -6.5', 'Over 224.5', 'BOS ML', 'Jamal Murray Over 24.5 Points'."""
    from bk_lab import teams

    s = " ".join((selection or "").split())
    if m := _PROP_RE.match(s):
        side = "over" if m.group(2).lower().startswith("o") else "under"
        return ParsedBet(f"player_{_PROP_STAT[m.group(4).lower()]}", side, float(m.group(3)), m.group(1))
    if m := _TOTAL_RE.match(s):
        return ParsedBet("total", "over" if m.group(1).lower().startswith("o") else "under", float(m.group(2)))
    if m := _ML_RE.match(s):
        return ParsedBet("moneyline", teams.canon(league, m.group(1)))
    if m := _TEAM_LINE_RE.match(s):
        ln = 0.0 if m.group(2).lower().startswith("p") else float(m.group(2))
        return ParsedBet("spread", teams.canon(league, m.group(1)), ln)
    return None


def parse_event_teams(event: str) -> tuple[str, str] | None:
    parts = re.split(r"\s+(?:@|at|vs\.?|v)\s+", event or "", flags=re.IGNORECASE)
    return (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else None


def link_bets(con, league_default: str = "nba") -> int:
    """Fill event_key/market/period/participant/line (when parseable) for bets that lack them."""
    from bk_lab.ingest.base import event_key

    rows = con.execute("""SELECT bet_id, placed_at, league, event, selection, line FROM bet_log
                          WHERE event_key IS NULL""").fetchall()
    n = 0
    for bet_id, placed_at, league, event, selection, _line in rows:
        lg = (league or league_default).lower()
        teams_ = parse_event_teams(event)
        pb = parse_selection(selection, lg)
        if not teams_ or not pb or placed_at is None:
            continue
        # the game is on or after the bet date; prefer a known event within 7 days
        cand = con.execute(
            """SELECT event_key, min(start_time) st FROM odds_snapshots
               WHERE league=? AND start_time >= ? - INTERVAL 1 HOUR AND start_time <= ? + INTERVAL 7 DAY
               GROUP BY 1 ORDER BY st""", [lg, placed_at, placed_at]).fetchall()
        want = event_key(lg, placed_at, *teams_).split(":", 2)[2]
        key = next((k for k, _ in cand if k.split(":", 2)[2] == want), None)
        if key is None:
            from bk_lab.fair.resolve import match_key
            m = match_key(event_key(lg, placed_at, *teams_), [k for k, _ in cand])
            key = m.canonical_key if m.method in ("exact", "fuzzy") else None
        if key is None:
            continue
        con.execute("""UPDATE bet_log SET event_key=?, market=coalesce(market, ?), period=?, participant=?,
                       line=coalesce(line, ?), selection_code=? WHERE bet_id=?""",
                    [key, pb.market, pb.period, pb.participant, pb.line, pb.selection, bet_id])
        n += 1
    return n
