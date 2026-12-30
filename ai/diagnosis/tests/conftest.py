from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "contracts"
SCHEMA_PATH = CONTRACTS / "test-event.v1.schema.json"
VALID_EXAMPLES = CONTRACTS / "examples" / "valid"
INVALID_EXAMPLES = CONTRACTS / "examples" / "invalid"
