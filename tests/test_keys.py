"""The 'Your free keys' box writes keys into .env without touching other lines."""
from backend import app as appmod


def test_write_env_keeps_other_lines(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# comment\nEIA_API_KEY=\nAISSTREAM_API_KEY=old\nPORT=8800\n")
    appmod.write_env({"EIA_API_KEY": "abc123", "AISSTREAM_API_KEY": "new"}, path=env)
    text = env.read_text()
    assert "EIA_API_KEY=abc123" in text
    assert "AISSTREAM_API_KEY=new" in text
    assert "AISSTREAM_API_KEY=old" not in text
    assert "# comment" in text and "PORT=8800" in text


def test_write_env_adds_missing_key(tmp_path):
    env = tmp_path / ".env"
    env.write_text("PORT=8800\n")
    appmod.write_env({"IG_API_KEY": "k"}, path=env)
    assert env.read_text().splitlines() == ["PORT=8800", "IG_API_KEY=k"]
