from src.file_reader import _extract_pdf_page_tables


class _FakePage:
    def __init__(self, by_strategy):
        self.by_strategy = by_strategy
        self.calls = []

    def extract_tables(self, table_settings=None):
        key = None
        if table_settings:
            key = (
                table_settings.get("vertical_strategy"),
                table_settings.get("horizontal_strategy"),
            )
        self.calls.append(key)
        return self.by_strategy.get(key, [])

def test_pdf_tables_prefer_first_strategy_with_results():
    """lines-таблица не должна смешиваться с фрагментами text-стратегии."""
    clean = [["Регион", "Наименование", "Адрес"], ["Москва", "Клиника", "ул. 1"]]
    fragmented = [["Москва", "Кли", "ника", "ул."], ["", "1", "", ""]]
    page = _FakePage(
        {
            ("lines", "lines"): [clean],
            ("text", "text"): [fragmented],
        }
    )
    tables = _extract_pdf_page_tables(page)
    assert tables == [clean]
    assert ("text", "text") not in page.calls
    assert None not in page.calls


def test_pdf_tables_fall_back_to_text_when_lines_empty():
    text_table = [["Москва", "Клиника", "ул. 1"], ["", "", ""]]
    page = _FakePage({("lines", "lines"): [], ("text", "text"): [text_table]})
    assert _extract_pdf_page_tables(page) == [text_table]
    assert ("text", "text") in page.calls


def test_pdf_tables_use_default_extract_as_last_resort():
    default_table = [["a", "b"], ["c", "d"]]
    page = _FakePage({None: [default_table]})
    assert _extract_pdf_page_tables(page) == [default_table]
