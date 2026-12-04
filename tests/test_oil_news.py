import io
import zipfile

from backend.lab import history


def _row(url: str, tone: float) -> str:
    f = [""] * 58
    f[34], f[57] = str(tone), url
    return "\t".join(f)


def _zip(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("20240101.export.CSV", "\n".join(lines))
    return buf.getvalue()


def test_counts_oil_articles_once_and_averages_tone():
    raw = _zip([
        _row("https://x.com/opec-cuts-oil-output", -4.0),
        _row("https://x.com/opec-cuts-oil-output", -2.0),   # same article, two events: counted once
        _row("https://x.com/brent-crude-rises", 2.0),
        _row("https://x.com/farmers-test-soil-quality", 1.0),   # "soil" is not oil
        _row("https://x.com/election-results", 0.5),
    ])
    oil, every, tone = history.parse_gdelt_day(raw)
    assert (oil, every) == (2, 4)
    assert tone == round((-3.0 + 2.0) / 2, 3)
