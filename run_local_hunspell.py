#!/usr/bin/env python3
"""
Локальная проверка осетинской орфографии через Hunspell.
Использует ТОТ ЖЕ словарь что и сайт ironau.ru (он работает на Hunspell в браузере).
БЕЗ платных API, БЕЗ запросов к серверу — всё локально и быстро.

Запуск:
    pip install spylls requests
    python run_local_hunspell.py
"""

import csv, json, os, sys, zipfile, io

INPUT_FILE  = "error_sentences.csv"
OUTPUT_CSV  = "result.csv"
OUTPUT_JSON = "result.json"
DIC_DIR     = "os_dict"   # сюда положим словарь

# Источники осетинского Hunspell-словаря (пробуем по очереди)
DICT_SOURCES = [
    # Firefox addon (.xpi = zip со словарём внутри)
    "https://addons.mozilla.org/firefox/downloads/latest/ossetic-spellchecking/latest.xpi",
    # GitHub зеркала словаря
    "https://github.com/wmononfminuib/ossetian-hunspell/archive/refs/heads/main.zip",
    "https://raw.githubusercontent.com/titoBouzout/Dictionaries/master/Ossetian.dic",
]

# ── Шаг 1: получаем словарь ──────────────────────────────────────────────────

def ensure_dict():
    """Скачивает и распаковывает осетинский словарь если его ещё нет"""
    aff = os.path.join(DIC_DIR, "os.aff")
    dic = os.path.join(DIC_DIR, "os.dic")
    if os.path.exists(aff) and os.path.exists(dic):
        print(f"Словарь уже есть в {DIC_DIR}/")
        return aff, dic

    os.makedirs(DIC_DIR, exist_ok=True)
    import requests

    for url in DICT_SOURCES:
        print(f"Пробую скачать словарь: {url}")
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code != 200:
                print(f"  ✗ HTTP {r.status_code}")
                continue

            # Если это zip/xpi — распаковываем и ищем .dic и .aff
            if url.endswith((".xpi", ".zip")) or r.headers.get("content-type","").startswith("application/zip"):
                z = zipfile.ZipFile(io.BytesIO(r.content))
                dic_name = next((n for n in z.namelist() if n.endswith(".dic")), None)
                aff_name = next((n for n in z.namelist() if n.endswith(".aff")), None)
                if dic_name and aff_name:
                    with open(dic, "wb") as f: f.write(z.read(dic_name))
                    with open(aff, "wb") as f: f.write(z.read(aff_name))
                    print(f"  ✓ Распакован словарь ({dic_name}, {aff_name})")
                    return aff, dic
                else:
                    print(f"  ✗ В архиве нет .dic/.aff. Содержимое: {z.namelist()[:10]}")
            # Если это голый .dic
            elif url.endswith(".dic"):
                with open(dic, "wb") as f: f.write(r.content)
                # минимальный .aff
                with open(aff, "w", encoding="utf-8") as f: f.write("SET UTF-8\n")
                print("  ✓ Скачан .dic (без аффиксов)")
                return aff, dic
        except Exception as e:
            print(f"  ✗ {e}")

    print("\n⚠️  Не удалось скачать словарь автоматически.")
    print("   Скачай вручную с https://www.ironau.ru/orfo/libreoffice.html")
    print("   (там ссылка на словарь для LibreOffice — это и есть os.dic + os.aff)")
    print(f"   Положи файлы os.dic и os.aff в папку {DIC_DIR}/ и запусти скрипт снова.")
    sys.exit(1)

# ── Шаг 2: парсим входной CSV ────────────────────────────────────────────────

def parse_input():
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        raw = f.read()
    _, data = raw.split("word|error_sentence|source_sentence", 1)
    rows = []
    for line in data.split("\n"):
        line = line.strip("\r\n")
        if not line:
            continue
        cols = line.split("|")
        if len(cols) >= 2 and cols[0].strip() and cols[1].strip():
            rows.append({"word": cols[0].strip(), "sentence": cols[1].strip()})
    return rows

# ── Шаг 3: проверяем через Hunspell (spylls = чистый Python, без C-библиотек) ─

def main():
    aff, dic = ensure_dict()

    try:
        from spylls.hunspell import Dictionary
    except ImportError:
        print("Установи: pip install spylls")
        sys.exit(1)

    # spylls грузит словарь по пути без расширения
    base = os.path.join(DIC_DIR, "os")
    print(f"Загружаю словарь Hunspell...")
    dictionary = Dictionary.from_files(base)

    import re
    def is_correct(word):
        return dictionary.lookup(word)

    # кэш предложений-исправлений, чтобы не считать одно и то же дважды
    _suggest_cache = {}
    def suggest(word):
        if word not in _suggest_cache:
            try:
                sug = list(dictionary.suggest(word))
            except Exception:
                sug = []
            _suggest_cache[word] = sug
        return _suggest_cache[word]

    def tokenize(sentence):
        # делим на слова, сохраняя позиции
        return re.findall(r'[\w\u0400-\u04FF\u04E6-\u04E7ӕӔ’\'-]+', sentence)

    rows = parse_input()
    print(f"Проверяю {len(rows)} предложений...\n")

    results = []
    for i, row in enumerate(rows):
        word = row["word"]
        sentence = row["sentence"]
        tokens = tokenize(sentence)

        # Какие слова Hunspell считает ошибочными (+ его варианты исправления)
        bad = []
        for pos, tok in enumerate(tokens, start=1):
            clean = tok.strip("«»\"'.,;:!?()—–-")
            if clean and not is_correct(clean):
                sug = suggest(clean)
                bad.append({"pos": pos, "word": tok, "fix": sug[0] if sug else ""})

        # Позиция нашего "целевого" ошибочного слова
        target_pos = next((p for p, t in enumerate(tokens, start=1)
                           if word.lower() in t.lower()), -1)

        # Нашёл ли checker именно наше слово
        found = any(word.lower() in b["word"].lower() or b["word"].lower() in word.lower()
                    for b in bad)

        # ── Колонка 3: исправленное предложение ──
        # Заменяем найденные ошибочные слова на первый вариант исправления чекера.
        corrected = sentence
        for b in bad:
            if b["fix"]:
                corrected = re.sub(r'(?<!\w)' + re.escape(b["word"]) + r'(?!\w)',
                                   b["fix"], corrected, count=1)

        # Позиции ошибок, найденных чекером (для колонок-результатов)
        err_positions = ", ".join(str(b["pos"]) for b in bad) or "-"
        detail = "; ".join(f" | {b['pos']}«{b['word']}»→«{b['fix']}»" for b in bad) or "ошибок не найдено"

        results.append({
            "word":                   word,
            "error_sentence":         sentence,
            "corrected_sentence":     corrected,        # колонка 3 (по ТЗ)
            "spellchecker_positions": err_positions,    # колонка 4: номера ошибочных слов
            "target_word_position":   target_pos,
            "spellchecker_found":     found,
            "spellchecker_details":   detail,
        })

        mark = "✓ нашёл" if found else "✗ пропустил"
        print(f"[{i+1}/{len(rows)}] «{word}» поз.{target_pos} → {mark}")

        if (i+1) % 100 == 0:
            _save(results)

    _save(results)

    # ── Итоговая сводка ───────────────────────────────────────────────────────
    found_n = sum(1 for r in results if r["spellchecker_found"])
    missed  = [r for r in results if not r["spellchecker_found"]]
    total   = len(results)

    with_num    = sum(1 for r in missed if any(c.isdigit() for c in r["word"]))
    with_hyphen = sum(1 for r in missed if "-" in r["word"])

    print(f"\n{'='*55}")
    print(f"Готово! Обработано: {total}")
    print(f"Spellchecker нашёл ошибку:  {found_n}/{total} = {100*found_n//max(total,1)}%")
    print(f"Spellchecker пропустил:     {len(missed)}/{total} = {100*len(missed)//max(total,1)}%")
    print(f"{'-'*55}")
    print("Из пропущенных:")
    print(f"  • с цифрами:          {with_num}")
    print(f"  • с дефисом:          {with_hyphen}")
    print(f"  • прочие словоформы:  {len(missed)-with_num-with_hyphen}")
    print(f"{'-'*55}")
    print("Примеры пропущенных ошибок:")
    for r in missed[:8]:
        print(f"  «{r['word']}»")
    print(f"{'='*55}")
    print(f"Файлы: {OUTPUT_CSV}, {OUTPUT_JSON}")

def _save(results):
    # Порядок колонок по ТЗ:
    # 1) слово с ошибкой  2) предложение с ошибкой  3) исправленное предложение
    # 4) номера слов, где чекер нашёл ошибку  + служебные колонки оценки
    fields = ["word", "error_sentence", "corrected_sentence",
              "spellchecker_positions", "target_word_position",
              "spellchecker_found", "spellchecker_details"]
    with open(OUTPUT_CSV, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, delimiter="|", extrasaction="ignore")
        w.writeheader(); w.writerows(results)
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
