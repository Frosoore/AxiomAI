#!/usr/bin/env bash
# The whole test suite in four parallel groups (about 2 minutes on 4 cores).
# Usage: PY=.venv/bin/python bash tools/run_tests.sh
# The Qt multimedia tests run apart: in the same process as torch they crash (TICKET-067).
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
export QT_QPA_PLATFORM=offscreen HF_HUB_OFFLINE=1 OMP_NUM_THREADS=1
PY=${PY:-python3}; W=$(mktemp -d); mkdir "$W"/{1,2,3,4}
QT="tests/test_ambiance_manager.py tests/test_help_system_mod.py tests/test_mods_dialog_ui.py tests/test_settings_dialog.py tests/test_sillytavern_mod.py tests/test_ui_mods_and_cli.py tests/test_vector_threading.py"
ALL=$(ls tests/test_*.py | grep -vxF "$(echo $QT | tr ' ' '\n')"); H=$((($(echo "$ALL" | wc -l) + 2) / 3))
for k in 1 2 3; do
    # shellcheck disable=SC2046
    HOME=$W/$k "$PY" -m pytest -q $(echo "$ALL" | tail -n +$(((k - 1) * H + 1)) | head -$H) -p no:cacheprovider > "$W/r$k" 2>&1 &
done
(HOME=$W/4 "$PY" -m pytest -q $QT -p no:cacheprovider > "$W/r4" 2>&1
 HOME=$W/4 "$PY" -m pytest -q mods/*/tests -p tests.conftest -p no:cacheprovider > "$W/r5" 2>&1) &
wait
for n in 1 2 3 4 5; do grep -E "^(FAILED|ERROR )" "$W/r$n"; tail -1 "$W/r$n"; done
"$PY" -c "import export_engine as e; print('forbidden imports:', e.check_headless(e.ENGINE_DIR))"
echo "Details: $W"
