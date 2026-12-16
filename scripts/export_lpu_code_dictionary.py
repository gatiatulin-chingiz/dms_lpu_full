"""Сборка docs/lpu_codes_dictionary.md из examples/СПИСОК ЛПУ.xls.

Код ЛПУ: RR TT NNNNN[-S], где
  RR    — код региона РФ (первые две цифры),
  TT    — тип ЛПУ: вид (П/С/Б/А/Н/Р/М/Ф/С/Т) + форма (К/Г/О/У/Ч),
  NNNNN — номер в реестре,
  -S    — суффикс филиала: число (порядковый номер) или мнемоника сети.

Интерпретации типов и мнемоник филиалов — ручные (по названиям клиник
в справочнике); сами данные и примеры — из файла, ничего не выдумано.
"""

from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.parse_lpu_list import load_lpu_list, materialize_lpu_list

LPU = ROOT / "examples" / "СПИСОК ЛПУ.xls"
OUT = ROOT / "docs" / "lpu_codes_dictionary.md"

CODE_RE = re.compile(r"^(\d{2})([А-ЯЁA-Z]{1,3})(\d{3,7})(?:-(.+))?$")

TYPE_LABELS = {
    "ПК": "поликлиника (коммерческая)",
    "ПГ": "поликлиника (государственная)",
    "СК": "стоматологическая клиника (коммерческая)",
    "СГ": "стоматология (государственная)",
    "БК": "больница / клиника (коммерческая)",
    "БГ": "больница (государственная)",
    "АК": "амбулаторная клиника (коммерческая)",
    "НК": "неотложная / скорая помощь (коммерческая)",
    "НГ": "неотложная / скорая помощь (государственная)",
    "РГ": "родильный дом (государственный)",
    "МЧ": "медсанчасть",
    "СУ": "санаторно-курортное учреждение",
    "ФО": "фармацевтическая организация (аптека)",
    "РК": "не расшифровано по данным (4 записи)",
    "ТТ": "тестовая запись реестра",
}

# Мнемоники филиалов. Слева — суффикс кода, справа — расшифровка по названию
# клиники в справочнике. Для сетей номер в мнемонике = номер клиники в сети.
SUFFIX_NOTES = {
    "ММЦП": "ММЦ на Красной Пресне (Медси)",
    "ММЦМч": "ММЦ на Мичуринском проспекте (Медси)",
    "КДЦБ5": "КДЦ на Белорусской, VIP-отделение (Медси)",
    "КДЦГ": "КДЦ в Грохольском переулке (Медси)",
    "КДЦМ": "КДЦ в Марьино (Медси)",
    "КДЦМч": "КДЦ на Мичуринском проспекте (Медси)",
    "КДЦМч5": "КДЦ на Мичуринском, отделение (Медси)",
    "КДЦП": "КДЦ на Красной Пресне (Медси)",
    "КДЦП5": "КДЦ на Красной Пресне, отделение (Медси)",
    "КДЦС": "КДЦ на Солянке (Медси)",
    "КДЦШ": "КДЦ на Широкой (Медси)",
    "КДЦЩ": "КДЦ в Щёлково (Медси)",
    "КБ1": "клиническая больница №1 (Медси, Отрадное)",
    "КБ2": "клиническая больница №2 (Медси, Боткинский проезд)",
    "ДПТ": "детская клиника на Трифоновской (Медси)",
    "ДЦПД": "департамент семейной медицины, Жуковка (Медси)",
    "Б55": "премиум-отделение на базе КДЦ Белорусская (Медси)",
    "С5": "премиум-отделение на базе КДЦ Солянка (Медси)",
    "М2": "детская клиника на Пироговской (Медси)",
    "ЛБ001": "СмартЛаб, Веласкеса (Медси)",
    "ЛБ002": "СмартЛаб, Васильцовский Стан (Медси)",
    "ЛБ003": "СмартЛаб, Татьянин парк (Медси)",
    "ЛБ004": "СмартЛаб, Ярцевская (Медси)",
    "ЛБ005": "СмартЛаб, Северный бульвар (Медси)",
    "МСК2": "«МРТ-Эксперт Столица», Калужский (сеть МРТ-Эксперт)",
    "МСК3": "«Клиника Эксперт Столица», Кутузовский (сеть МРТ-Эксперт)",
    "СПБ3": "Медси Санкт-Петербург, Дыбенко",
    "СПБ4": "Медси Санкт-Петербург, Гаккелевская",
    "9/1": "филиал 9/1 (Дентокласс, Осташковская)",
    "640025БГ-2": "самовложенный код филиала (СМЦ ФМБА, Балаково)",
    "не исп": "«не используется» (МБУЗ КДЦ «Здоровье»)",
}


# В справочнике у 86/89 стоит «Тюменская»; это субъекты в составе области.
REGION_OVERRIDES = {
    "00": "Зарубежные страны",
    "79": "Еврейская АО",
    "80": "ДНР",
    "81": "ЛНР",
    "83": "Ненецкий АО",
    "86": "Ханты-Мансийский АО — Югра",
    "87": "Чукотский АО",
    "89": "Ямало-Ненецкий АО",
    "91": "Республика Крым",
}
_REGION_PREFIX = re.compile(
    r"^(?:Респ\.|край\.|обл\.|г\.|Аобл\.|АО\.)\s*|^\.",
)


def _region_name(code: str, raw: str) -> str:
    if code in REGION_OVERRIDES:
        return REGION_OVERRIDES[code]
    return _REGION_PREFIX.sub("", raw).strip() or raw


def _suffix_note(suffix: str) -> str:
    if suffix in SUFFIX_NOTES:
        return SUFFIX_NOTES[suffix]
    up = suffix.upper()
    if up.startswith("КПП"):
        return "клиника сети КПП (клинико-поликлинические подразделения), номер — код клиники"
    if up.startswith("СМАРТ ЛБ"):
        return "СМАРТ СмартЛаб, номер совпадает с ЛБ-точкой"
    if up.startswith("СМАРТ"):
        return "СМАРТ-клиника, номер совпадает с номером КПП"
    return ""


def build(path: Path = LPU) -> str:
    df = materialize_lpu_list(load_lpu_list(path=path, filename=path.name))
    regions: dict[str, Counter] = defaultdict(Counter)
    types: dict[str, list[str]] = defaultdict(list)
    suffixes: dict[str, list[str]] = defaultdict(list)
    unparsed: list[str] = []
    for _, rec in df.iterrows():
        code = str(rec.get("_lpu_code") or "").strip()
        name = str(rec.get("_lpu_name_short") or rec.get("_lpu_name") or "").strip()
        m = CODE_RE.match(code)
        if not m:
            if code:
                unparsed.append(code)
            continue
        reg, typ, _num, suf = m.group(1), m.group(2), m.group(3), m.group(4) or ""
        regions[reg][str(rec.get("_lpu_region") or "").strip()] += 1
        types[typ].append(name)
        if suf:
            suffixes[suf].append(name)

    lines: list[str] = []
    lines.append("# Коды ЛПУ: словарь")
    lines.append("")
    lines.append(
        f"Собрано из `examples/{path.name}` на {date.today():%d.%m.%Y}. "
        "Пересобрать: `python scripts/export_lpu_code_dictionary.py`."
    )
    lines.append("")
    lines.append("## Структура кода")
    lines.append("")
    lines.append("`RR TT NNNNN[-S]`:")
    lines.append("")
    lines.append("- `RR` — код региона РФ (первые две цифры);")
    lines.append("- `TT` — код типа ЛПУ. Для П/С/Б/А/Н/Р это вид + форма собственности "
                 "(вторая буква: К коммерческая, Г государственная); отдельные коды — "
                 "МЧ медсанчасть, ФО фармацевтическая организация, СУ санаторно-курортное "
                 "учреждение, ТТ тестовая запись;")
    lines.append("- `NNNNN` — номер ЛПУ в реестре;")
    lines.append("- `-S` — филиал: число (порядковый номер подразделения) или мнемоника сети.")
    lines.append("")
    lines.append(f"Разобрано записей: {sum(len(v) for v in types.values())}; "
                 f"непустых кодов иного формата: {len(unparsed)}"
                 + (f" (например, `{unparsed[0]}`)" if unparsed else "") + ".")
    lines.append("")
    lines.append("## Регионы (`RR`)")
    lines.append("")
    lines.append("| Код | Регион | Записей |")
    lines.append("| --- | --- | ---: |")
    for reg in sorted(regions):
        raw_region = regions[reg].most_common(1)[0][0]
        lines.append(
            f"| {reg} | {_region_name(reg, raw_region)} | {sum(regions[reg].values())} |"
        )
    lines.append("")
    lines.append("## Типы ЛПУ (`TT`)")
    lines.append("")
    lines.append("| Код | Расшифровка | Записей | Примеры |")
    lines.append("| --- | --- | ---: | --- |")
    for typ, names in sorted(types.items(), key=lambda kv: -len(kv[1])):
        label = TYPE_LABELS.get(typ, "—")
        examples = "; ".join(dict.fromkeys(names[:3]))
        lines.append(f"| {typ} | {label} | {len(names)} | {examples} |")
    lines.append("")
    lines.append("## Суффиксы (`-S`)")
    lines.append("")
    numeric = {s: n for s, n in suffixes.items() if s.isdigit()}
    lines.append(
        f"Числовые суффиксы (`-1` … `-{max(numeric, key=int)}`): порядковый номер филиала "
        f"или подразделения в сети — {sum(len(v) for v in numeric.values())} записей. "
        "Само число смысловой нагрузки не несёт."
    )
    lines.append("")
    lines.append("Мнемонические суффиксы (буквенные и составные):")
    lines.append("")
    lines.append("| Суффикс | Расшифровка | Записей | Пример клиники |")
    lines.append("| --- | --- | ---: | --- |")
    for suf in sorted(suffixes, key=lambda s: (not s.isdigit(), s)):
        if suf.isdigit():
            continue
        note = _suffix_note(suf) or "— (в данных не расшифровано)"
        example = suffixes[suf][0] if suffixes[suf] else ""
        lines.append(f"| `{suf}` | {note} | {len(suffixes[suf])} | {example} |")
    lines.append("")
    lines.append(
        "> Примечание: тип и мнемоника филиала — интерпретация по названиям клиник "
        "в справочнике. Для одной и той же сети номер в `КПП N`, `СМАРТ N` и `ЛБ00N` "
        "обозначает один и тот же филиал (например, `КПП 43` и `СМАРТ 43` — Покрышкина)."
    )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(build(), encoding="utf-8")
    print(f"Готово: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
