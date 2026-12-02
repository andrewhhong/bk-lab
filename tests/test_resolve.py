from bk_lab.fair import resolve

A = ["ncaab:2026-12-02:michigan~ohio-st", "ncaab:2026-12-02:michigan-state~purdue",
     "ncaab:2026-12-02:jackson-state~memphis", "ncaab:2026-12-02:miami-florida~alabama",
     "ncaab:2026-12-02:miami-ohio~central-michigan"]


def test_exact():
    assert resolve.match_key(A[0], A).method == "exact"


def test_nickname_and_abbrev():
    m = resolve.match_key("ncaab:2026-12-02:jackson-st~memphis-tigers", A)
    assert m.canonical_key == A[2] and m.method == "fuzzy"


def test_michigan_vs_michigan_state():
    m = resolve.match_key("ncaab:2026-12-02:michigan-wolverines~ohio-state-buckeyes", A)
    assert m.canonical_key == A[0]
    m = resolve.match_key("ncaab:2026-12-02:michigan-st~purdue", A)
    assert m.canonical_key == A[1]


def test_miami_disambiguated_by_opponent():
    assert resolve.match_key("ncaab:2026-12-02:miami~alabama", A).canonical_key == A[3]
    assert resolve.match_key("ncaab:2026-12-02:miami~central-michigan", A).canonical_key == A[4]


def test_date_must_match_and_none():
    assert resolve.match_key("ncaab:2026-12-03:jackson-st~memphis", A).method == "none"
    assert resolve.match_key("ncaab:2026-12-02:duke~unc", A).method == "none"


def test_soccer_suffixes():
    anchors = ["epl:2026-12-02:arsenal~brentford"]
    assert resolve.match_key("epl:2026-12-02:arsenal-fc~brentford-fc", anchors).canonical_key == anchors[0]


def test_ambiguous_tie_rejected():
    anchors = ["x:2026-12-02:a-b~c", "x:2026-12-02:a-d~c"]
    assert resolve.match_key("x:2026-12-02:a~c", anchors).method == "ambiguous"
