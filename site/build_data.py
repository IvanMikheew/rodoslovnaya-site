#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""site/build_data.py — конвертация регистров case/*.csv + photos/РАЗБОР-ФОТО.md → site/data.js

Запуск:  python site/build_data.py   (из корня ROOT или из site/)
Зависимости: только stdlib (csv/json/re).
Выход: site/data.js — одна строка `window.TREE_DATA = {...};` (без fetch, работает с file://).
"""
import csv
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
CASE = ROOT / "case"
OUT = SITE / "data.js"

WARNINGS = []


def warn(msg):
    WARNINGS.append(msg)


def read_csv(name):
    path = CASE / name
    if not path.exists():
        sys.exit(f"НЕ НАЙДЕН: {path}")
    with io.open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def split_ids(s):
    return [x.strip() for x in re.split(r"[;,]", s or "") if x.strip()]


def year_of(s):
    m = re.search(r"\d{4}", s or "")
    return int(m.group()) if m else 0


def short_name(label):
    """«Фамилия И.О.» из «Имя Отчество Фамилия (…)»."""
    t = re.sub(r"\s*\(.*?\)", " ", label or "").split()
    if not t:
        return ""
    if len(t) == 1:
        return t[0]
    if len(t) == 2:
        return f"{t[1]} {t[0][0]}."
    return f"{t[2]} {t[0][0]}. {t[1][0]}."


def trim60(s):
    s = re.sub(r"\s+", " ", (s or "").strip())
    if len(s) <= 60:
        return s
    cut = s[:60]
    sp = cut.rfind(" ")
    return (cut[:sp] if sp > 20 else cut) + "…"


def clean_md(s):
    s = (s or "").replace("**", "")
    s = re.sub(r"\s+", " ", s).strip()
    return s.strip("| ").strip()


# ---------------------------------------------------------------- persons
def load_persons():
    rows = read_csv("person-register.csv")
    persons, seen = [], set()
    for r in rows:
        pid = r["person_id"].strip()
        if pid in seen:
            warn(f"ДУБЛЬ id персоны: {pid}")
            continue
        seen.add(pid)
        living = r["living_status"].strip() in ("living", "living-unknown")
        notes = (r["notes"] or "").strip()
        questions = []
        for sent in re.split(r"(?<=[.;])\s+", notes):
            if re.search(r"[?]|уточнить|неизвест|надо|сверить|проверить", sent, re.I):
                q = sent.strip(" .;")
                if q and q not in questions:
                    questions.append(q)
        persons.append({
            "id": pid,
            "name": short_name(r["preferred_label"].strip()),
            "nameAsWritten": (r["names_as_written"] or r["preferred_label"]).strip(),
            "birth": (r["birth_estimate"] or "").strip(),
            "death": (r["death_estimate"] or "").strip(),
            "places": (r["places"] or "").strip(),
            "status": (r["candidate_status"] or "").strip(),
            "living": living,
            "_birth_year": year_of(r["birth_estimate"]),
            "notes": notes,
            "questions": questions,
            "photos": [],
            "claims": [],
            "artifacts": split_ids(r["source_artifact_ids"]),
            "family": [],
        })
    return persons


# ---------------------------------------------------------------- edges
def load_edges():
    rows = read_csv("relationship-register.csv")
    edges, seen = [], set()
    kind_map = {"parent-of": "parent", "spouse": "spouse", "married-to": "spouse"}
    for r in rows:
        rid = r["relationship_id"].strip()
        if rid in seen:
            warn(f"ДУБЛЬ id связи: {rid}")
            continue
        seen.add(rid)
        rt = r["relationship_type"].strip()
        kind = kind_map.get(rt)
        if kind is None:
            warn(f"неизвестный тип связи {rid}: {rt} — пропущена")
            continue
        status = (r["status"] or "").strip()
        rationale = (r["rationale"] or "").strip()
        label = ""
        if status == "hypothesis":
            if not rationale:
                warn(f"hypothesis-связь {rid} без rationale")
                label = "гипотеза"
            else:
                label = trim60(rationale)
        edges.append({
            "id": rid,
            "a": r["person_a_id"].strip(),
            "b": r["person_b_id"].strip(),
            "kind": kind,
            "status": status,
            "confidence": (r["confidence"] or "").strip(),
            "rationale": rationale,
            "label": label,
        })
    return edges


# ---------------------------------------------------------------- claims / artifacts
def load_claims():
    rows = read_csv("claims-register.csv")
    out, seen = {}, set()
    for r in rows:
        cid = r["claim_id"].strip()
        if cid in seen:
            warn(f"ДУБЛЬ id claim: {cid}")
            continue
        seen.add(cid)
        out[cid] = {
            "text": (r["claim_text"] or "").strip(),
            "rationale": (r["rationale"] or "").strip(),
            "confidence": (r["confidence"] or "").strip(),
            "status": (r["status"] or "").strip(),
            "next_action": (r["next_action"] or "").strip(),
            "artifacts": split_ids(r["artifact_ids"]),
            "_subjects": split_ids(r["subject_person_ids"]),
        }
    return out


def load_artifacts():
    rows = read_csv("artifact-register.csv")
    out, seen = {}, set()
    for r in rows:
        aid = r["artifact_id"].strip()
        if aid in seen:
            warn(f"ДУБЛЬ id артефакта: {aid}")
            continue
        seen.add(aid)
        out[aid] = {
            "title": (r["source_title"] or "").strip(),
            "url": (r["source_url_or_path"] or "").strip(),
            "ref": (r["archival_reference"] or "").strip(),
            "type": (r["source_type"] or "").strip(),
            "claims": split_ids(r["related_claim_ids"]),
        }
    return out


# ---------------------------------------------------------------- photos (md)
def load_photos():
    path = CASE / "photos" / "РАЗБОР-ФОТО.md"
    if not path.exists():
        warn("нет photos/РАЗБОР-ФОТО.md — фото не собраны")
        return []
    photos = {}  # file -> entry (порядок — как в файле)
    for line in io.open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        if re.fullmatch(r"[-:\s|]+", "".join(cells)):
            continue
        fname = cells[0]
        if not fname.lower().endswith(".jpg"):
            continue
        if len(cells) >= 4:
            caption, who = cells[2], cells[3]
        else:  # таблица «Подписи владельца»: Файл | Подпись | Статус
            caption, who = cells[1], ""
        if fname in photos:
            old = photos[fname]
            c, w = clean_md(caption), clean_md(who)
            if c and c not in old["caption"]:
                old["caption"] = (old["caption"] + " / " + c).strip(" /")
            if w and w not in old["who"]:
                old["who"] = (old["who"] + " / " + w).strip(" /")
            continue
        photos[fname] = {
            "file": "../case/photos/archive/" + fname,
            "who": clean_md(who),
            "caption": clean_md(caption),
            "persons": [],
            "approx": False,
        }
    out = []
    for p in photos.values():
        text = p["who"] + " " + p["caption"]
        p["persons"] = sorted(set(re.findall(r"P-\d{4}", text)))
        p["approx"] = bool(re.search(r"P-\d{4}\?", text)) or bool(
            re.search(r"кандидат|предположительно|вероятно", text, re.I)
        )
        if len(p["who"]) > 400:
            p["who"] = p["who"][:400] + "…"
        if len(p["caption"]) > 400:
            p["caption"] = p["caption"][:400] + "…"
        out.append(p)
    return out


# ---------------------------------------------------------------- layout
def build_layout(persons, edges):
    """Детерминированная раскладка: поколения по parent-связям, ветки горизонтально,
    супруги/сопarentы рядом, дети по центру родителей; пост-проход по строкам — без наложений."""
    ids = [p["id"] for p in persons]
    pset = set(ids)
    gen = {i: 0 for i in ids}
    parent_edges = [e for e in edges if e["kind"] == "parent" and e["a"] in pset and e["b"] in pset]
    for _ in range(len(ids) + 2):
        changed = False
        for e in parent_edges:
            if gen[e["b"]] < gen[e["a"]] + 1:
                gen[e["b"]] = gen[e["a"]] + 1
                changed = True
        if not changed:
            break

    # юниты: сопarentы одного ребёнка + супруги (union-find)
    parent_of = {i: i for i in ids}

    def find(x):
        while parent_of[x] != x:
            parent_of[x] = parent_of[parent_of[x]]
            x = parent_of[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent_of[rb] = ra

    kids = {}
    for e in parent_edges:
        kids.setdefault(e["b"], []).append(e["a"])
    for ps in kids.values():
        for p in ps[1:]:
            union(ps[0], p)
    for e in edges:
        if e["kind"] == "spouse" and e["a"] in pset and e["b"] in pset:
            union(e["a"], e["b"])

    units = {}
    for i in ids:
        units.setdefault(find(i), []).append(i)
    unit_of = {i: find(i) for i in ids}

    child_units = {u: set() for u in units}
    for e in parent_edges:
        ua, ub = unit_of[e["a"]], unit_of[e["b"]]
        if ua != ub:
            child_units[ua].add(ub)

    # «сироты» (нет ни одной связи) — отдельная нижняя строка
    linked = set()
    for e in edges:
        linked.add(e["a"])
        linked.add(e["b"])
    orphans = sorted(i for i in ids if i not in linked)
    orphan_gen = max(gen.values()) + 1 if gen else 0

    byear = {p["id"]: p["_birth_year"] for p in persons}

    def ukey(u):
        return (min(byear.get(m, 9999) for m in units[u]), min(units[u]))

    slot = [0.0]
    placed = {}   # id -> x в слотах (float)
    urange = {}   # unit -> (min,max) слоты

    def place(u, stack):
        if u in urange or u in stack:
            return
        stack.add(u)
        ch = sorted(child_units.get(u, ()), key=ukey)
        for c in ch:
            place(c, stack)
        members = sorted(units[u], key=lambda m: (byear.get(m, 9999), m))
        n = len(members)
        ch_ok = [c for c in ch if c in urange]
        if ch_ok:
            center = (urange[ch_ok[0]][0] + urange[ch_ok[-1]][1]) / 2
        else:
            center = slot[0] + (n - 1) / 2
            slot[0] += n
        xs = [center + (k - (n - 1) / 2) for k in range(n)]
        for m, x in zip(members, xs):
            placed[m] = x
        urange[u] = (xs[0], xs[-1])
        stack.remove(u)

    for u in sorted(units, key=ukey):
        if any(m in orphans for m in units[u]):
            continue
        place(u, set())

    # не размещённые (циклы) — в строку сирот
    fallback = []
    for i in ids:
        if i not in placed:
            placed[i] = slot[0]
            slot[0] += 1
            gen[i] = max(gen[i], orphan_gen)
            fallback.append(i)
    for i in orphans:
        placed[i] = slot[0]
        slot[0] += 1
        gen[i] = orphan_gen
    orphans = sorted(set(orphans) | set(fallback))

    # в пиксели + пост-проход: минимум 190px между центрами в одной строке
    SLOT, ROW = 190, 150
    pos = {i: {"x": round(placed[i] * SLOT, 1), "y": gen[i] * ROW} for i in ids}
    # сироты — сеткой (по 8 в строку), иначе одна строка из 25 слишком широкая
    ORPH_COLS = 8
    for idx, pid in enumerate(orphans):
        col, sub = idx % ORPH_COLS, idx // ORPH_COLS
        pos[pid] = {"x": round(col * SLOT, 1),
                    "y": (orphan_gen + sub) * ROW}
    rows = {}
    for i, p in pos.items():
        rows.setdefault(p["y"], []).append(i)
    for y in sorted(rows):
        row = sorted(rows[y], key=lambda i: (pos[i]["x"], i))
        minx = -1e9
        for i in row:
            x = max(pos[i]["x"], minx)
            pos[i]["x"] = round(x, 1)
            minx = x + SLOT
    return pos


# ---------------------------------------------------------------- main
def main():
    persons = load_persons()
    edges = load_edges()
    claims = load_claims()
    artifacts = load_artifacts()
    photos = load_photos()

    pset = {p["id"] for p in persons}
    by_id = {p["id"]: p for p in persons}

    for e in edges:
        if e["a"] not in pset:
            warn(f"связь {e['id']}: нет персоны {e['a']}")
        if e["b"] not in pset:
            warn(f"связь {e['id']}: нет персоны {e['b']}")
    linked = set()
    for e in edges:
        linked.add(e["a"])
        linked.add(e["b"])
    for p in persons:
        if p["id"] not in linked:
            warn(f"персона {p['id']} без связей ({p['name']})")

    # claims → персоны
    for cid, c in claims.items():
        for pid in c.pop("_subjects"):
            if pid in by_id and cid not in by_id[pid]["claims"]:
                by_id[pid]["claims"].append(cid)

    # photos → персоны
    for ph in photos:
        for pid in ph["persons"]:
            if pid not in pset:
                warn(f"фото {Path(ph['file']).name}: нет персоны {pid}")
            else:
                by_id[pid]["photos"].append(ph["file"])

    # family из рёбер
    fam = {p["id"]: [] for p in persons}
    for e in edges:
        if e["a"] not in pset or e["b"] not in pset:
            continue
        if e["kind"] == "parent":
            fam[e["b"]].append({"id": e["a"], "kind": "parent"})
            fam[e["a"]].append({"id": e["b"], "kind": "child"})
        else:
            fam[e["a"]].append({"id": e["b"], "kind": "spouse"})
            fam[e["b"]].append({"id": e["a"], "kind": "spouse"})
    for p in persons:
        seen, out = set(), []
        for f in fam[p["id"]]:
            if f["id"] not in seen:
                seen.add(f["id"])
                out.append(f)
        p["family"] = out

    # артефакты: прямые + из claims персоны; вопросы дополняются next_action
    for p in persons:
        aids = list(p["artifacts"])
        for cid in p["claims"]:
            aids.extend(claims[cid]["artifacts"])
        seen, out = set(), []
        for a in aids:
            if a in artifacts and a not in seen:
                seen.add(a)
                out.append(a)
        p["artifacts"] = out
        for cid in p["claims"]:
            na = claims[cid]["next_action"].strip()
            if na and na not in p["questions"]:
                p["questions"].append(na)

    # раскладка
    pos = build_layout(persons, edges)

    # минимизация живых (whitelist полей)
    stripped = 0
    for p in persons:
        p["x"], p["y"] = pos[p["id"]]["x"], pos[p["id"]]["y"]
        if p["living"]:
            stripped += 1
            y = re.search(r"\d{4}", p["birth"])
            for k in ("nameAsWritten", "death", "places", "notes",
                      "questions", "photos", "claims", "artifacts"):
                p.pop(k, None)
            p["birth"] = y.group() if y else ""
            p["_birth_year"] = year_of(p["birth"])
    if stripped:
        warn(f"живых персон минимизировано (whitelist): {stripped}")

    for p in persons:
        p.pop("_birth_year", None)

    data = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "persons": persons,
        "edges": edges,
        "claims": claims,
        "artifacts": artifacts,
        "photos": photos,
    }
    js = "window.TREE_DATA = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";"
    OUT.write_text(js, encoding="utf-8")

    n_cl = sum(len(p.get("claims", [])) for p in persons)
    print(f"{len(persons)} персон / {len(edges)} связей / {len(claims)} claims / {len(photos)} фото")
    print(f"связей claim↔персона: {n_cl}; артефактов: {len(artifacts)}; запись: {OUT}")
    if WARNINGS:
        print("Предупреждения:")
        for w in WARNINGS:
            print("  -", w)


if __name__ == "__main__":
    main()
