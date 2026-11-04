"""Prepare deterministic legacy field fixes on the deployed connection patch."""
import ast
import hashlib
import pathlib
import sys

from prepare_patch import replace_once

BASE_SHA256 = "ba00703f18ed3aa298645f7d25f25c07b4d7a3353ac19f86b55fda9fa627a5f4"


def patch_fields(source):
    # The caller passes raw tenths for these three LED registers. Preserve
    # those raw integers instead of multiplying them by ten a second time.
    for name in ("temp", "humi", "noise"):
        source = replace_once(source, "int({} * 10)".format(name), "int({})".format(name))
    source = replace_once(source, 'args=("wind_speed", wind_dir_value)',
                          'args=("wind_speed", wind_speed_value)')
    source = replace_once(source, 'args=("wind_dir", wind_speed_value)',
                          'args=("wind_dir", wind_dir_value)')
    source = replace_once(
        source, 'MeasuringConf["water_level"]["sensorType"], register_water_level)))',
        '"water_level", register_water_level)))'
    )
    source = replace_once(
        source, '.find_one({"sensorType": sensor_type}).sort("date", -1)',
        '.find_one({"measuringNo": MeasuringConf[measuring_type]["measuringNo"]},\n'
        '                      sort=[("date", -1)])'
    )
    source = replace_once(source, 'if find_record and not find_record["execEndAt"]:',
                          'if find_record and not find_record.get("execEndAt"):')
    ast.parse(source)
    return source


def main():
    original, destination = (pathlib.Path(p) for p in sys.argv[1:])
    raw = original.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASE_SHA256:
        raise SystemExit("Deployed baseline changed; re-review required")
    if original.resolve() == destination.resolve() or destination.exists():
        raise SystemExit("Destination must be a new staging file")
    destination.write_text(patch_fields(raw.decode("utf-8")), encoding="utf-8", newline="\n")
    print("STAGED=" + str(destination))


if __name__ == "__main__":
    main()
