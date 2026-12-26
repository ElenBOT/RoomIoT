#!/bin/bash
# Curl checks for /ctl/* (default http://127.0.0.1:8081).
# Does not call production mutating APIs. Does not hit delete/clear on /api.
set -euo pipefail
BASE="${BASE:-http://127.0.0.1:8081}"
fail=0
say() { printf '%s\n' "$*"; }
chk() {
  local name="$1" expect="$2" body="$3"
  if printf '%s' "$body" | grep -Eq "$expect"; then
    say "OK  $name"
  else
    say "FAIL $name (expected /$expect/)"
    say "  body: ${body:0:400}"
    fail=1
  fi
}

say "== GET /ctl/health =="
H=$(curl -fsS "$BASE/ctl/health")
chk health '"ok":\s*true' "$H"
chk health_dry '"dry_run":\s*true' "$H"
chk health_gpio '"gpio_enabled":\s*false' "$H"

say "== GET /ctl/state =="
S=$(curl -fsS "$BASE/ctl/state")
chk state_ok '"ok":\s*true' "$S"
chk state_note 'last-sent' "$S"

say "== POST /ctl/state brand=daikin =="
B=$(curl -fsS -X POST -H 'Content-Type: application/json' -d '{"brand":"daikin"}' "$BASE/ctl/state")
chk brand '"brand":"daikin"' "$B"

say "== POST /ctl/send power on (force) =="
SEND=$(curl -sS -X POST -H 'Content-Type: application/json' \
  -d '{"state":{"power":"on","mode":"cool","set":26,"fan":"auto","swing":"off","sleep":"off"},"force":true,"source":"test"}' \
  "$BASE/ctl/send")
chk send_ok '"ok":\s*true' "$SEND"
chk send_dry '"dry_run":\s*true' "$SEND"
chk send_proto 'DAIKIN' "$SEND"

say "== POST /ctl/rules/validate =="
V=$(curl -fsS -X POST -H 'Content-Type: application/json' \
  -d '{"text":"rule \"api-test\" if temp >= 28 for 10 min then power on, set 26"}' \
  "$BASE/ctl/rules/validate")
chk val_ok '"ok":\s*true' "$V"

say "== POST bad rule =="
VB=$(curl -sS -X POST -H 'Content-Type: application/json' \
  -d '{"text":"rule \"x\" if foo >= 1 then power on"}' \
  "$BASE/ctl/rules/validate")
chk val_bad '"ok":\s*false' "$VB"

say "== CRUD rule + simulate =="
# unique name to avoid collisions
NAME="api-tmp-$(date +%s)"
CR=$(curl -fsS -X POST -H 'Content-Type: application/json' \
  -d "{\"text\":\"rule \\\"$NAME\\\" enabled no if temp >= 0 then power off\"}" \
  "$BASE/ctl/rules")
chk create '"ok":\s*true' "$CR"
RID=$(python3 -c 'import json,sys; d=json.loads(sys.argv[1]); print((d.get("rules") or [d.get("rule")])[0]["id"])' "$CR")
say "created id=$RID"
SIM=$(curl -sS -X POST -H 'Content-Type: application/json' \
  -d "{\"text\":\"rule \\\"$NAME\\\" if temp >= 0 then power off\",\"from\":$(($(date +%s)-3600)),\"to\":$(date +%s)}" \
  "$BASE/ctl/rules/simulate")
chk sim '"ok":\s*true' "$SIM"
DEL=$(curl -fsS -X DELETE "$BASE/ctl/rules/$RID")
chk del '"deleted"' "$DEL"

say "== GET /ctl/log =="
L=$(curl -fsS "$BASE/ctl/log?limit=5")
chk log '"ok":\s*true' "$L"

say "== t52u hub: GET /hub/status, GET /hub/devices, PUT invalid (no change), / = home =="
HS=$(curl -fsS "$BASE/hub/status")
chk hub_status '"ok":\s*true' "$HS"
chk hub_temp '"status":\s*"(working|starting|disconnected)"' "$HS"
HD=$(curl -fsS "$BASE/hub/devices")
chk hub_devices '"id":\s*"temp"' "$HD"
code=$(curl -sS -o /tmp/hub-bad-body -w '%{http_code}' -X PUT -H 'Content-Type: application/json' -d '{"devices":[{"id":"x","type":"toaster"}]}' "$BASE/hub/devices" || true)
if [ "$code" = "400" ]; then say "OK  hub_put_invalid (400)"; else say "FAIL hub_put_invalid $code"; fail=1; fi
say "== t53u: GET /hub/settings (prod rate read-only), PUT invalid → 400, page.html, DHT11 label =="
HT=$(curl -fsS "$BASE/hub/settings")
chk hub_settings '"temp_locked":\s*true' "$HT"
chk hub_settings_live '"sample_interval_s":\s*[0-9]+' "$HT"
code=$(curl -sS -o /dev/null -w '%{http_code}' -X PUT -H 'Content-Type: application/json' -d '{"sampling":{"light":{"interval_s":1}}}' "$BASE/hub/settings" || true)
if [ "$code" = "400" ]; then say "OK  hub_settings_put_invalid (400)"; else say "FAIL hub_settings_put_invalid $code"; fail=1; fi
chk hub_dht11 '"model":\s*"DHT11"' "$HD"
# t57u: the temp device itself no longer carries an AHT21 page label
# (TYPES.models may still list AHT21 as a known alternative module)
if python3 -c "import json,sys
d=json.loads(sys.argv[1])
src=next(x['source'] for x in d['registry']['devices'] if x['id']=='temp')
assert src.get('model')=='DHT11' and 'page_label' not in src and 'AHT21' not in json.dumps(src)" "$HD"
then say "OK  hub_temp_source_dht11"; else say "FAIL hub_temp_source_dht11"; fail=1; fi
chip=$(curl -fsS "$BASE/index.html")
chk temp_chip_dht11 'data-i18n="tempChip">DHT11' "$chip"
if echo "$chip" | grep -q AHT21; then say "FAIL temp_page_no_aht21"; fail=1; else say "OK  temp_page_no_aht21"; fi
code=$(curl -sS -o /dev/null -w '%{http_code}' "$BASE/page.html?id=none")
if [ "$code" = "200" ]; then say "OK  page_template (200)"; else say "FAIL page_template $code"; fail=1; fi
HM=$(curl -fsS "$BASE/")
chk root_home 'data-page="home"' "$HM"

say "== t59u: sensor definitions (/hub/sensors) — read-only checks, nothing is saved =="
SL=$(curl -fsS "$BASE/hub/sensors")
chk sensors_list '"id":\s*"dht11"' "$SL"
chk sensors_list_bh '"id":\s*"bh1750"' "$SL"
chk sensors_list_ens '"id":\s*"ens160"' "$SL"
chk sensors_schema '"schema_version":\s*1' "$SL"
post() { curl -fsS -X POST -H 'Content-Type: application/json' --data-binary "$2" "$BASE$1"; }
DT=$(curl -fsS "$BASE/hub/sensors/dht11")
T=$(post /hub/sensors/test "$(python3 -c "import json,sys;print(json.dumps(json.loads(sys.argv[1])['def']))" "$DT")")
chk sensors_test_dht11_latest 'latest stored reading' "$T"
chk sensors_test_dht11_nomem '/dev/mem not touched' "$T"
if python3 -c "import json,sys
j=json.loads(sys.argv[1]); assert j['ok'], j
assert j['values']['temp'] is not None and j['values']['hum'] is not None, j" "$T"; then say "OK  sensors_test_dht11_values"; else say "FAIL sensors_test_dht11_values ${T:0:300}"; fail=1; fi
TP=$(curl -fsS "$BASE/hub/sensors/templates/aht21")
T2=$(post /hub/sensors/test "$(python3 -c "import json,sys;print(json.dumps(json.loads(sys.argv[1])['def']))" "$TP")")
chk sensors_test_template '"ok":\s*true' "$T2"
CK=$(post /hub/sensors/check '{"script":"def read(ctx):\n    import os\n    return {}"}')
chk sensors_check_rejects_import '"line":\s*2' "$CK"
CF=$(post /hub/sensors/conflicts "$(python3 -c "import json,sys
d=json.loads(sys.argv[1])['def']; d['pins'][0]['gpio']='PA5'; d['pins'][0].pop('num',None); print(json.dumps(d))" "$(curl -fsS "$BASE/hub/sensors/templates/dht11")")")
chk sensors_conflict_pa5 '"severity":\s*"error".*PA5' "$CF"
EX=$(curl -fsS "$BASE/hub/sensors/export")
chk sensors_export '"format":\s*"roomiot-sensors"' "$EX"
IM=$(curl -fsS -X POST -H 'Content-Type: application/json' --data-binary "$EX" "$BASE/hub/sensors/import?dry=1&overwrite=1")
chk sensors_import_dry '"ok":\s*true,\s*"dry_run":\s*true' "$IM"
VN=$(curl -fsS "$BASE/hub/sensors/values?tz=480")
chk sensors_values '"lux":\s*[0-9]' "$VN"
now=$(date +%s); t1=$((now-now%60)); t0=$((t1-3600))
SE=$(curl -fsS "$BASE/hub/sensors/bh1750/series?from=$t0&to=$t1&step=60&tz=480")
chk sensors_series '"rows":\s*\[\[' "$SE"
code=$(curl -sS -o /dev/null -w '%{http_code}' "$BASE/hub/sensors/dht11/series?from=$t0&to=$t1&step=60" || true)
if [ "$code" = "400" ]; then say "OK  sensors_series_real_refused (400)"; else say "FAIL sensors_series_real_refused $code"; fail=1; fi
code=$(curl -sS -o /dev/null -w '%{http_code}' -X DELETE "$BASE/hub/sensors/dht11" || true)
if [ "$code" = "405" ] || [ "$code" = "501" ]; then say "OK  sensors_no_delete ($code)"; else say "FAIL sensors_no_delete $code"; fail=1; fi
code=$(curl -sS -o /dev/null -w '%{http_code}' "$BASE/sensors.html")
if [ "$code" = "200" ]; then say "OK  sensors_page (200)"; else say "FAIL sensors_page $code"; fail=1; fi
code=$(curl -sS -o /dev/null -w '%{http_code}' "$BASE/api/delete?x=1" || true)
if [ "$code" = "403" ]; then say "OK  api-delete GET blocked (403)"; else say "FAIL api-delete GET $code"; fail=1; fi

say "== t65u: sensord pipeline (dev only) =="
SD=$(curl -sS "$BASE/hub/sensord" || true)
chk sensord_status '"running":\s*true' "$SD"
chk sensord_templates '"name":\s*"dht11_proxy"' "$(curl -sS "$BASE/hub/sensord/templates" || true)"
chk sensord_ctx_bh1750 '"status":\s*"ready"' "$(curl -sS "$BASE/hub/ctx/bh1750" || true)"
chk reading_from_sensord '"source":\s*"sensord"' "$(curl -sS "$BASE/hub/sensors/bh1750/readings/lux" || true)"
chk build_status '"current":\s*\{' "$(curl -sS "$BASE/hub/sensors/bh1750/build" || true)"
chk driver_info_readonly '"root_steps"' "$(curl -sS "$BASE/hub/sensors/dht11/driver" || true)"
code=$(curl -sS -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' -H 'X-Forwarded-For: 10.0.0.9' -d '{}' "$BASE/hub/sensors/bh1750/build/test" || true)
if [ "$code" = "403" ]; then say "OK  build_refused_when_proxied (403)"; else say "FAIL build_refused_when_proxied $code"; fail=1; fi
PROD="${PROD:-http://127.0.0.1:8080}"
pb=$(curl -sS "$PROD/hub/sensord" 2>/dev/null || true)
if printf '%s' "$pb" | grep -q '"sensord"'; then say "FAIL production 8080 answers /hub/sensord"; fail=1; else say "OK  production 8080 has no /hub/sensord"; fi

say "== POST /api/delete still blocked on 8081 =="
code=$(curl -sS -o /tmp/ctl-del-body -w '%{http_code}' -X POST "$BASE/api/delete" || true)
body=$(cat /tmp/ctl-del-body 2>/dev/null || true)
if [ "$code" = "405" ] || [ "$code" = "403" ]; then
  say "OK  api-delete blocked ($code)"
else
  say "FAIL api-delete status $code $body"
  fail=1
fi

if [ "$fail" -ne 0 ]; then
  say "SOME CHECKS FAILED"
  exit 1
fi
say "ALL API CHECKS PASSED"
