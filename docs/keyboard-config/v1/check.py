"""Validate exported ybkbd/1 snapshots. Usage: python check.py [snapshot.json ...]"""
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    def unique_fields(pairs):
        result = {}
        for name, value in pairs:
            require(name not in result, f"duplicate JSON field: {name}")
            result[name] = value
        return result

    def invalid_number(token):
        raise ValueError(f"not a JSON number: {token}")

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields,
                      parse_constant=invalid_number)


SCHEMA = read_json(ROOT / "snapshot.schema.json")
Draft202012Validator.check_schema(SCHEMA)
VALIDATOR = Draft202012Validator(SCHEMA)


def validate(snapshot):
    VALIDATOR.validate(snapshot)
    board, config = snapshot["device"], snapshot["config"]
    caps, layers = board["capabilities"], set(board["layers"])
    actions = set(caps["actions"])
    for collection, field in (("keys", "keyId"), ("encoders", "encoderId"), ("leds", "ledId")):
        items = board[collection]
        require(len({item[field] for item in items}) == len(items), f"duplicate {field}")
    leds = {led["ledId"] for led in board["leds"]}
    for control in board["keys"] + board["encoders"]:
        missing = set(control["ledIds"]) - leds
        require(not missing, f"{control['label']}: unknown LED(s) {sorted(missing)}")
    matrix = [(k["matrix"]["row"], k["matrix"]["col"]) for k in board["keys"] if "matrix" in k]
    require(len(set(matrix)) == len(matrix), "duplicate matrix intersection")

    inputs = {f"key:{int(k['keyId'])}" for k in board["keys"]}
    for enc in board["encoders"]:
        edges = ["up", "down", "press"] if enc["hasPress"] else ["up", "down"]
        inputs.update(f"encoder:{int(enc['encoderId'])}:{edge}" for edge in edges)
    bindings = config["bindings"]
    diff = inputs ^ set(bindings)
    require(not diff, f"inputs and bindings differ: {sorted(diff)}")
    require("fn" in layers or not actions.intersection({"inherit", "layer:fn"}), "single layer advertises Fn actions")
    for address, mapping in bindings.items():
        require(set(mapping) == layers, f"{address}: layer set differs from device")
        for layer, action in mapping.items():
            require(action in actions, f"{address}.{layer}: unsupported {action}")
            require(action != "inherit" or layer == "fn", f"{address}.{layer}: inherit is Fn-only")
            if action == "layer:fn":
                require(layer == "base" and not address.endswith((":up", ":down")),
                        f"{address}.{layer}: Fn requires a holdable base input")

    light, value = caps["lighting"], config["lighting"]
    require((light is None) == (value is None), "lighting capability/config mismatch")
    if light is None:
        require(not any(a.startswith("light:") for a in actions), "light actions without lighting capability")
    else:
        require(bool(leds), "lighting capability with no LEDs")
        require(value["effect"] in light["effects"], "lighting effect not advertised")
        require(("color" in value) == light["rgb"], "RGB capability/color mismatch")

    # The snapshot must also fit in a compact read reply at the largest request ID.
    reply = {"v": "ybkbd/1", "id": 4294967295, "ok": True, "data": snapshot}
    line = json.dumps(reply, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    require(len(line.encode("utf-8")) <= 131072, "read reply exceeds 131072 bytes")


if __name__ == "__main__":
    paths = [Path(arg) for arg in sys.argv[1:]] or sorted((ROOT / "examples").glob("*.json"))
    for path in paths:
        try:
            validate(read_json(path))
        except ValidationError as exc:
            sys.exit(f"{path}: {exc.json_path}: {exc.message}")
        except (OSError, ValueError) as exc:
            sys.exit(f"{path}: {exc}")
        print(f"OK {path.name}")
