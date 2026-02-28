#!/bin/bash
# run_sync.sh — Download all tracked municipalities in priority order.
# Usage: nohup /volume3/py/mza-sync/run_sync.sh >> /volume3/py/mza-sync/mza_data/sync_all.log 2>&1 &

set -e
cd /volume3/py/mza-sync

# Fix any stuck "downloading" pages from previous interrupted runs
python3 -c "
import sqlite3
conn = sqlite3.connect('mza_data/mza.db')
n = conn.execute(\"UPDATE pages SET status='pending' WHERE status='downloading'\").rowcount
conn.commit()
if n: print(f'Fixed {n} stuck pages')
conn.close()
"

echo "=== Starting full sync at $(date) ==="

# All municipality IDs in priority order
# Priority 1: Core parishes
MUNIS=(
  2635   # Zlín-Příluky
  842    # Luhačovice
  1865   # Vizovice
  2990   # Vizovice-2
  2610   # Šumice
  # Priority 2: Key municipalities
  2007   # Zlín (Gottwaldov)
  2949   # Želechovice nad Dřevnicí
  797    # Lípa
  366    # Fryšták
  1803   # Velehrad
  1293   # Pozlovice
  1740   # Uherský Brod
  2980   # Uherský Brod-předměstí
  421    # Holešov
  2210   # Holešov-předměstí
  # Priority 3: Zlín surroundings
  2435   # Malenovice
  2470   # Mladcová
  2373   # Kudlov
  2263   # Jaroslavice
  2402   # Lhotka
  2698   # Salaš
  2428   # Lužkovice
  2315   # Klečůvka
  2344   # Kostelec u Štípy
  2769   # Štípa
  586    # Kaňovice
  82     # Bohuslavice u Zlína
  2008   # Zlínské paseky
  998    # Napajedla
  2966   # Žlutava
  # Priority 4: Fryšták area
  2168   # Dolní Ves
  2229   # Horní Ves
  2881   # Vítová
  132    # Březnice
  # Priority 5: Vizovice/Slušovice area
  1535   # Slušovice
  511    # Hvozdná
  119    # Bratřejov
  135    # Březová
  538    # Jasenná
  851    # Lutonina
  343    # Držková
  1292   # Pozděchov
  845    # Lukov
  849    # Lukoveček
  1345   # Racková
  1827   # Veselá
  # Priority 6: Luhačovice surroundings
  839    # Ludkovice
  1329   # Provodov
  1478   # Sehradice
  2674   # Řetechov
  2832   # Újezdec u Luhačovic
  2313   # Kladná-Žilín
  2312   # Kladná
  2961   # Žilín
  1248   # Podkopná Lhota
  2175   # Doubravy
  49     # Biskupice
  486    # Hrobice
  # Priority 7: Lhoty and surroundings
  440    # Horní Lhota
  298    # Dolní Lhota
  990    # Mysločovice
  2705   # Sazovice
  1715   # Trnava
  1933   # Zádveřice-Raková
  2925   # Zádveřice
  # Priority 8: Holešov/Kroměříž area
  2345   # Kostelec u Holešova
  2911   # Všetuly
  2823   # Tučapy
  1455   # Rymice
  88     # Bořenovice
  1332   # Prusinovice
  745    # Kurovice
  501    # Hulín
  841    # Ludslavice
  766    # Lechotice
  1413   # Roštění
  1977   # Zdounky
  585    # Kanice
  807    # Líšná
  # Priority 9: Uherské Hradiště area
  1823   # Velký Ořechov
  1275   # Polešovice
  1038   # Nezdenice
  525    # Jalubí
  2492   # Nedakonice
  1796   # Vážany
  89     # Bořetice
  1148   # Ořechov
)

TOTAL=${#MUNIS[@]}
COUNT=0

for MUNI_ID in "${MUNIS[@]}"; do
  COUNT=$((COUNT + 1))
  echo ""
  echo "=== [$COUNT/$TOTAL] Syncing municipality $MUNI_ID at $(date) ==="
  python3 -m mza_sync.cli sync -m "$MUNI_ID" || echo "WARNING: sync failed for $MUNI_ID"
done

echo ""
echo "=== Full sync completed at $(date) ==="
echo "=== Final status ==="
python3 -m mza_sync.cli status
