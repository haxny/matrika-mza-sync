#!/usr/bin/env python3
"""Look up obec_ids for a list of municipalities via MZA autocomplete API."""

from __future__ import annotations

import json
import time
import sys
import httpx

API_URL = "https://www.mza.cz/actapublica/ajax/matrika/autocomplete_obec"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://www.mza.cz/actapublica/matrika/hledani",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
}

# Deduplicated list from user's request
MUNICIPALITIES = [
    "Příluky",
    "Luhačovice",
    "Zlín",
    "Želechovice",
    "Lípa",
    "Fryšták",
    "Dolní Ves",
    "Horní Ves",
    "Holešov",
    "Kostelec u Holešova",
    "Ořechov",
    "Velký Ořechov",
    "Velehrad",
    "Pozlovice",
    "Uherský Brod",
    "Doubravy",
    "Polichno",
    "Klečůvka",
    "Trnava",
    "Veselá",
    "Polešovice",
    "Malý Ořechov",
    "Pozděchov",
    "Racková",
    "Zádveřice",
    "Hvozdná",
    "Bratřejov",
    "Březová",
    "Lužkovice",
    "Mysločovice",
    "Sehradice",
    "Řetechov",
    "Paseky",
    "Mladcová",
    "Lutonina",
    "Březnice",
    "Jaroslavice",
    "Lhotka",
    "Sazovice",
    "Slušovice",
    "Hovězí",
    "Mokrá",
    "Žlutava",
    "Ludslavice",
    "Kurovice",
    "Hulín",
    "Vítová",
    "Lukov",
    "Lukoveček",
    "Prusinovice",
    "Ludkovice",
    "Provodov",
    "Hrobice",
    "Lhota u Vsetína",
    "Biskupice",
    "Roštění",
    "Vážany",
    "Štípa",
    "Žilín",
    "Kladná",
    "Kladná-Žilín",
    "Kaňovice",
    "Kostelec u Štípy",
    "Horní Lhota",
    "Dolní Lhota",
    "Podkopná Lhota",
    "Napajedla",
    "Jasenná",
    "Kudlov",
    "Újezdec u Luhačovic",
    "Nezdenice",
    "Všetuly",
    "Jalubí",
    "Nedakonice",
    "Újezdec",
    "Rymice",
    "Bohuslavice",
    "Bořenovice",
    "Bořetice",
    "Líšná",
    "Domaželice",
    "Tučapy",
    "Lechotice",
    "Salaš",
    "Malenovice",
    "Liptál",
    "Držková",
    "Kanice",
    "Zdounky",
    "Šumice",
    "Vizovice",
]

def lookup(name: str, client: httpx.Client) -> list[dict]:
    """Query MZA autocomplete for a municipality name."""
    resp = client.get(API_URL, params={"term": name})
    resp.raise_for_status()
    data = resp.json()
    # API sometimes returns empty strings as separators
    return [m for m in data if isinstance(m, dict) and m.get("id")]


def main():
    results = []
    ambiguous = []
    not_found = []

    with httpx.Client(timeout=15, headers=HEADERS, follow_redirects=True) as client:
        for name in MUNICIPALITIES:
            time.sleep(0.3)
            try:
                matches = lookup(name, client)
            except Exception as e:
                print(f"ERROR: {name}: {e}", file=sys.stderr)
                not_found.append(name)
                continue

            if not matches:
                print(f"NOT FOUND: {name}", file=sys.stderr)
                not_found.append(name)
                continue

            if len(matches) == 1:
                m = matches[0]
                results.append({
                    "query": name,
                    "obec_id": int(m["id"]),
                    "label": m.get("value", m.get("label", "")),
                })
                print(f"OK: {name} -> {m['id']}", file=sys.stderr)
            else:
                # Multiple matches - store all for review
                ambiguous.append({
                    "query": name,
                    "matches": [{"obec_id": int(m["id"]), "label": m.get("value", m.get("label", ""))} for m in matches],
                })
                print(f"AMBIGUOUS: {name} -> {len(matches)} matches", file=sys.stderr)
                for m in matches:
                    print(f"  {m['id']}: {m.get('value', '')}", file=sys.stderr)

    output = {
        "found": results,
        "ambiguous": ambiguous,
        "not_found": not_found,
    }
    print(json.dumps(output, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
