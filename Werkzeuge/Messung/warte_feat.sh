s="${MESSORDNER:-$TEMP/begehung_messung}"; R="$(cd "$(dirname "$0")/../.." && pwd)"; L="$R/Streaming/Laufzeit/Unreal-Stream.log"
sleep 20; for i in $(seq 1 120); do grep -q "augen_feat" "$L" 2>/dev/null && break; sleep 5; done; echo gestartet; sleep 150; touch $s/augen_los.txt
for i in $(seq 1 900); do [ -f $s/augen_fertig.txt ] && break; sleep 5; done; ls $s/augen_fertig.txt; cat $s/feat/$1/werte.txt | head -100
