"""Read-only sample, device-heartbeat, raw-frame and recent-log audit."""
import argparse
import datetime
import pathlib
import re
import struct

import redis
from pymongo import MongoClient


def valid_crc(frame):
    crc = 0xFFFF
    for byte in frame[:-2]:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc == int.from_bytes(frame[-2:], "little")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", required=True, help="Local site timestamp: YYYY-MM-DD HH:MM:SS")
    args = parser.parse_args()
    since = datetime.datetime.strptime(args.since, "%Y-%m-%d %H:%M:%S")
    now = datetime.datetime.now()
    database = MongoClient("localhost", 27017, serverSelectionTimeoutMS=5000).kuangshan
    cache = redis.Redis(socket_timeout=5)
    print("NOW", now.isoformat())
    for point in database.environmental_measuring_point_base_info.find({}, {"_id": 0}):
        number = point["measuringNo"]
        latest = database.environmental_measuring_point_real_time_data.find_one(
            {"measuringNo": number}, {"_id": 0}, sort=[("date", -1)]
        )
        if latest:
            print("LATEST", point.get("sensorName"), latest["date"],
                  "age_s=", round((now - latest["date"]).total_seconds(), 1),
                  "value=", latest.get("value"))
        future = database.environmental_measuring_point_real_time_data.find_one(
            {"measuringNo": number, "date": {"$gt": now}}, {"_id": 0, "date": 1}
        )
        if future:
            print("FUTURE_SAMPLE_FOUND", number, future)
    for device in database.environmental_devices.find({}, {"_id": 0}):
        number = device["deviceNo"]
        print("HEARTBEAT", device.get("deviceName"), cache.get("envAct:" + number),
              "ttl_s=", cache.ttl("envAct:" + number))
        print("LAST_STATUS", database.environmental_devices_status.find_one(
            {"deviceNo": number}, {"_id": 0}, sort=[("date", -1)]
        ))
    log_names = ["tcp_env", "env_realtime_reporting", "env_status_reporting",
                 "gnss_realtime_reporting", "slope_realtime_reporting",
                 "rtk_tcp", "circular_reporting", "channel_heartbeat_reporting"]
    for name in log_names:
        path = pathlib.Path("/tmp/" + name + "_error.log")
        if not path.exists():
            print("LOG_MISSING", path.name)
            continue
        recent = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                when = datetime.datetime.strptime(line[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                if recent:
                    recent.append(line)
                continue
            if when >= since:
                recent.append(line)
        errors = [line for line in recent if re.search(
            r"ERROR|Traceback|OSError|KeyError|AttributeError|Too many open files", line
        )]
        print("RECENT_LOG", name, "lines=", len(recent), "error_lines=", len(errors))
        for line in errors[-3:]:
            print("ERROR_DETAIL", line)
        if name == "tcp_env":
            frames = re.findall(r"接收到的数据16进制为: ([0-9a-f]+), length: 58", "\n".join(recent))
            if frames:
                frame = bytes.fromhex(frames[-1])
                print("RAW_ENV_CRC_OK", valid_crc(frame))
                print("RAW_ENV_SENSOR_REGISTERS", struct.unpack(">12H", frame[3:-2])[4:])


if __name__ == "__main__":
    main()
