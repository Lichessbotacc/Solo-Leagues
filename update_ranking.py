#!/usr/bin/env python3
"""
Solo Leagues – Automatic Ranking Updater
Supports: Ultrabullet, Bullet, Blitz, Rapid

Usage:
    python update_ranking.py               # all leagues
    python update_ranking.py ultrabullet   # one league only
"""

import json
import os
import shutil
import sys
import time
import requests

LEAGUES = {
    "ultrabullet": {"team_id": "solo-ultrabullet-league", "label": "Solo Ultrabullet League"},
    "bullet":      {"team_id": "solo-bullet-league",      "label": "Solo Bullet League"},
    "blitz":       {"team_id": "solo-blitz-league",       "label": "Solo Blitz League"},
    "rapid":       {"team_id": "solo-rapid-league",       "label": "Solo Rapid League"},
}

API_BASE       = "https://lichess.org/api"
TOKEN          = os.environ["LICHESS_TOKEN"]
HEADERS_NDJSON = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/x-ndjson"}
HEADERS        = {"Authorization": f"Bearer {TOKEN}"}
BOOSTER_LEVELS = [2.0, 1.9, 1.8, 1.7, 1.6, 1.5, 1.4, 1.3, 1.2, 1.1]

RANKING_MARKER = "## Ranking:"


def ranking_file(key):
    return f"ranking_{key}.json"

def load(key):
    with open(ranking_file(key), "r", encoding="utf-8") as f:
        return json.load(f)

def save(key, data):
    with open(ranking_file(key), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def merge_duplicates(players):
    """Führt Namen zusammen, die sich nur in Groß-/Kleinschreibung unterscheiden."""
    merged = {}  # kleingeschriebener Name -> (Anzeigename, Daten)
    for name, d in players.items():
        low = name.lower()
        if low not in merged:
            merged[low] = (name, d)
            continue
        old_name, old = merged[low]
        print(f"  🔗 Zusammengeführt: {old_name} {old} + {name} {d}")
        booster = max(old.get("booster") or 0, d.get("booster") or 0) or None
        merged[low] = (name, {**old, **d,
                              "points": old["points"] + d["points"],
                              "booster": booster})
    return dict(merged.values())

def find_player(players, username):
    """Sucht ohne Beachtung der Schreibweise und übernimmt die neue Schreibweise."""
    if username not in players:
        for name in list(players):
            if name.lower() == username.lower():
                players[username] = players.pop(name)
                print(f"    ✏️  Umbenannt: {name} → {username}")
                break
        else:
            players[username] = {"points": 0, "booster": None}
    return players[username]

def get_new_tournaments(team_id, last_processed):
    url = f"{API_BASE}/team/{team_id}/arena?status=30"
    resp = requests.get(url, headers=HEADERS_NDJSON, timeout=30)
    resp.raise_for_status()
    all_finished = [json.loads(l) for l in resp.text.strip().splitlines() if l.strip()]
    new = []
    for t in all_finished:
        if t.get("id") == last_processed:
            break
        new.append(t)
    new.reverse()  # oldest first
    return new

def get_results(tournament_id):
    url = f"{API_BASE}/tournament/{tournament_id}/results"
    resp = requests.get(url, headers=HEADERS_NDJSON, timeout=60, stream=True)
    resp.raise_for_status()
    return [json.loads(l) for l in resp.iter_lines() if l]

def get_current_description(team_id):
    """Holt die aktuelle Teambeschreibung von Lichess."""
    resp = requests.get(f"{API_BASE}/team/{team_id}", headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.json().get("description", "")

def build_ranking_section(sorted_players):
    """Erstellt nur den Ranking-Abschnitt (ab ## Ranking:)."""
    lines = [RANKING_MARKER]
    for i, (u, d) in enumerate(sorted_players[:100], 1):
        boost = f" ({d['booster']}x boost next arena)" if d.get("booster") else ""
        lines.append(f"{i}. @{u}: {d['points']}{boost}")
    return "\n".join(lines)

def update_description(team_id, sorted_players):
    """Ersetzt nur den Ranking-Abschnitt, lässt den Rest der Beschreibung unberührt."""
    current = get_current_description(team_id)

    if RANKING_MARKER in current:
        # Alles vor ## Ranking: behalten, nur Ranking-Teil ersetzen
        before = current[:current.index(RANKING_MARKER)]
    else:
        # Kein Ranking-Abschnitt vorhanden → ans Ende anhängen
        before = current.rstrip() + "\n\n"

    new_description = before + build_ranking_section(sorted_players)

    resp = requests.post(
        f"{API_BASE}/team/{team_id}/description",
        headers=HEADERS,
        data={"text": new_description},
        timeout=30,
    )
    if resp.status_code == 200:
        print("  ✅ Ranking-Abschnitt aktualisiert.")
    else:
        print(f"  ⚠️  Description update fehlgeschlagen: {resp.status_code} – {resp.text}")

def process(key, config):
    print(f"\n{'='*50}\n🏟️  {config['label']}\n{'='*50}")
    data = load(key)
    players = merge_duplicates(data["players"])
    repaired = len(players) < len(data["players"])
    if repaired:
        shutil.copy(ranking_file(key), ranking_file(key) + ".bak")

    new = get_new_tournaments(config["team_id"], data.get("last_processed_tournament"))

    if not new and not repaired:
        print("  No new tournaments.")
        return False

    print(f"  {len(new)} new tournament(s).")
    for t in new:
        tid = t["id"]
        print(f"\n  📋 {t.get('fullName', tid)} ({tid})")
        results = get_results(tid)
        if not results:
            print("  No results, skipping.")
            continue
        results.sort(key=lambda r: r.get("score", 0), reverse=True)

        for entry in results:
            u, score = entry["username"], entry.get("score", 0)
            player = find_player(players, u)
            b = player["booster"]
            if b:
                score = int(score * b)
                print(f"    {u}: ×{b} = {score} pts")
            else:
                print(f"    {u}: +{score} pts")
            player["points"] += score

        for u in players:
            players[u]["booster"] = None
        for i, entry in enumerate(results[:10]):
            u = entry["username"]
            find_player(players, u)["booster"] = BOOSTER_LEVELS[i]
            print(f"    🔥 {BOOSTER_LEVELS[i]}x → {u}")

        data["last_processed_tournament"] = tid
        time.sleep(1)

    sorted_players = sorted(players.items(), key=lambda x: x[1]["points"], reverse=True)
    data["players"] = dict(sorted_players)
    save(key, data)
    print(f"\n  💾 Saved ranking_{key}.json")
    print("  📊 Top 5: " + ", ".join(f"{u}({d['points']})" for u, d in sorted_players[:5]))
    update_description(config["team_id"], sorted_players)
    return True


def main():
    if len(sys.argv) > 1:
        key = sys.argv[1]
        if key not in LEAGUES:
            print(f"❌ Unknown: '{key}'. Choose: {', '.join(LEAGUES)}")
            sys.exit(1)
        to_run = {key: LEAGUES[key]}
    else:
        to_run = LEAGUES

    changed = [process(k, c) for k, c in to_run.items()]
    print("\n✅ All done!" if any(changed) else "\n✅ Nothing to update.")


if __name__ == "__main__":
    main()
