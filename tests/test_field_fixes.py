"""Exercise the actual legacy functions without accessing devices or databases."""
import ast
import os
import pathlib
import queue
import sys
import types
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
from prepare_field_fixes import patch_fields


class FieldFixesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source_path = os.getenv("ENV_FIX_BASE_SOURCE")
        if not source_path:
            raise unittest.SkipTest("Set ENV_FIX_BASE_SOURCE to the private deployed baseline")
        cls.before = pathlib.Path(source_path).read_text(encoding="utf-8")
        cls.source = patch_fields(cls.before)
        cls.tree = ast.parse(cls.source)

    def execute_functions(self, names, namespace):
        nodes = [n for n in self.tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
        self.assertEqual({n.name for n in nodes}, set(names))
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "fieldfix", "exec"), namespace)
        return namespace

    def test_led_registers_do_not_double_scale(self):
        namespace = self.execute_functions(
            ["send_to_led"],
            dict(LED_MSG_QUEUE=queue.Queue(), LED_ADDR="01", LED_FUNC="10",
                 LED_REGI_ADDR="000A", LED_REGI_NUM="0008", LED_DATA_NUM="10",
                 data_to_hex=lambda v, length: format(v & 65535, "04X"),
                 modbus_crc=lambda data: data + "0000"),
        )
        namespace["send_to_led"](246, 708, 9, 19, 595, 1.2, 247, 140)
        raw = namespace["LED_MSG_QUEUE"].get_nowait()
        registers = [int.from_bytes(raw[i:i+2], "big") for i in range(7, 23, 2)]
        self.assertEqual(registers, [246, 708, 9, 19, 595, 12, 247, 140])

    def fault_namespace(self, latest):
        collection = Mock()
        collection.find_one.return_value = latest
        config = {
            "water_level": dict(measuringNo="test-water", sensorType="0007",
                                sensorName="water", numericUnit="m"),
            "pm25": dict(measuringNo="test-pm25", sensorType="0014",
                         sensorName="pm25", numericUnit="unit"),
        }
        import datetime
        namespace = self.execute_functions(
            ["abnormal_detection"], dict(
                db=types.SimpleNamespace(environmental_measuring_point_exception_data=collection),
                MeasuringConf=config, datetime=datetime, logger=Mock(),
            )
        )
        return namespace, collection

    def test_fault_query_uses_point_and_sort_parameter(self):
        namespace, collection = self.fault_namespace(None)
        namespace["abnormal_detection"]("water_level", -1)
        collection.find_one.assert_called_once_with(
            {"measuringNo": "test-water"}, sort=[("date", -1)]
        )
        collection.insert_one.assert_called_once()

    def test_open_fault_without_end_field_is_not_duplicated(self):
        namespace, collection = self.fault_namespace({"measuringNo": "test-pm25"})
        namespace["abnormal_detection"]("pm25", 65535)
        collection.insert_one.assert_not_called()

    def test_fault_arguments_match_sensor_and_water_uses_config_key(self):
        handler = next(n for n in self.tree.body if isinstance(n, ast.ClassDef) and n.name == "MyTCPHandler")
        detector_args = []
        for node in ast.walk(handler):
            if isinstance(node, ast.Call):
                args = {kw.arg: kw.value for kw in node.keywords}
                if (isinstance(args.get("target"), ast.Name)
                        and args["target"].id == "abnormal_detection"):
                    detector_args.append(ast.unparse(args["args"]))
        self.assertIn("('wind_speed', wind_speed_value)", detector_args)
        self.assertIn("('wind_dir', wind_dir_value)", detector_args)
        self.assertIn("('water_level', register_water_level)", detector_args)

    def test_save_and_connection_functions_are_preserved(self):
        old = ast.parse(self.before)
        before = {n.name: ast.dump(n) for n in old.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        after = {n.name: ast.dump(n) for n in self.tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        for name in ("save_realtime_data", "tcp_server", "led_client", "wind_dir"):
            self.assertEqual(before[name], after[name], name)


if __name__ == "__main__":
    unittest.main()
