from backend.brain import Brain, DATA


def test_extra_files_are_loaded_once():
    b = Brain()
    ids = [r["id"] for r in b.rows]
    assert len(ids) == len(set(ids))
    assert any(i.startswith("PAP-") for i in ids)
    assert b.stats()["papers"] >= 10


def test_paper_rules_are_searchable():
    hits = Brain().match("EIA inventory surprise over-reaction reversal", limit=5)
    assert any(h["id"].startswith("PAP-") for h in hits)


def test_missing_extra_dir_is_fine(tmp_path):
    b = Brain(extra_dir=tmp_path / "none")
    assert b.rows and not any(r["id"].startswith("PAP-") for r in b.rows)
