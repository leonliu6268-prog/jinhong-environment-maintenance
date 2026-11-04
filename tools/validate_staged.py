"""Verify the staged integration preserves all sensor parsing and save logic."""
import ast
import pathlib
import sys


def methods(source):
    tree = ast.parse(source)
    result = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            result[node.name] = node
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    result[node.name + "." + child.name] = child
    return result


original = methods(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
patched = methods(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8"))
changed = {"MyTCPHandler.connection_made", "MyTCPHandler.connection_lost", "tcp_server", "led_client"}
count = 0
for name, node in original.items():
    if name in changed:
        continue
    candidate = patched[name]
    if name == "MyTCPHandler.data_received":
        # Only the connection guard prefix may differ in sensor processing.
        candidate.body = candidate.body[1:]
    assert ast.dump(node) == ast.dump(candidate), "Sensor behavior changed: " + name
    count += 1
print("UNCHANGED_SENSOR_FUNCTIONS=" + str(count))
