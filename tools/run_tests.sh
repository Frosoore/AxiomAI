#!/usr/bin/env bash
# The whole test suite, four lots at a time (about 2 minutes on 4 cores).
# Usage: PY=.venv/bin/python bash tools/run_tests.sh
# The Qt multimedia tests run apart: in the same process as torch they crash (TICKET-067).
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
export QT_QPA_PLATFORM=offscreen HF_HUB_OFFLINE=1 OMP_NUM_THREADS=1
export PY=${PY:-python3}; W=$(mktemp -d); export W
QT="tests/test_ambiance_manager.py tests/test_help_system_mod.py tests/test_mods_dialog_ui.py tests/test_settings_dialog.py tests/test_sillytavern_mod.py tests/test_ui_mods_and_cli.py tests/test_vector_threading.py"
# Lots of files taken one after the other by four workers; the long Qt group first.
{
    echo "$QT"
    ls tests/test_*.py | grep -vxF "$(echo $QT | tr ' ' '\n')" | xargs -n 9
    echo "$(echo mods/*/tests) -p tests.conftest"
} | xargs -P 4 -I{} sh -c 'd=$(mktemp -d "$W/XXXX"); HOME=$d "$PY" -m pytest -q {} -p no:cacheprovider > "$d/log" 2>&1'
cat "$W"/*/log | grep -E "^(FAILED|ERROR )"
cat "$W"/*/log | grep -E "^[0-9]+ .* in [0-9.]+s" | grep -oE "[0-9]+ (passed|failed|skipped|errors?)" \
    | awk '{n[$2] += $1} END {for (k in n) printf "%d %s  ", n[k], k; print ""}'
echo "Lots without a result: $(grep -LE "^[0-9]+ .* in [0-9.]+s" "$W"/*/log | wc -l)"
"$PY" -c "import export_engine as e; print('forbidden imports:', e.check_headless(e.ENGINE_DIR))"
echo "Details: $W"
