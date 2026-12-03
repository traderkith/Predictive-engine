

def test_season_nervous_is_a_subset_of_season():
    from backend.lab import playbook as P, research as R
    m = R.Market.load()
    season = {h.id: h for h in R.build(m)}["season"].signals
    nerv = P._high_prob_signals(m)["season_nervous"]
    assert nerv and set(nerv) <= set(season) and all(season[i] == d for i, d in nerv.items())
    assert min(m.p.dates[i] for i in nerv) >= "2007"
