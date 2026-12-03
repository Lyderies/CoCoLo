"""ONE-3 driver (run as a child Python under the start counter): attest.py's REAL billing path (observe, sign, check, record)
in the wizard's own process. Only the orchestration CLI's body is replaced by a recording endpoint (no provider network);
attest's run_cli, the in-process hand-over (inproc._hand_off_cli -> execute -> guarded), descriptors and ssh-keygen are real."""
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "scripts"))

from setup_wizard import effects, inproc  # noqa: E402

folder = Path(sys.argv[1])
attest = effects.attest()
key = folder / "owner-key"
subprocess.run([attest.SSH_KEYGEN, "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
os.chmod(key, 0o600)
PROJECT = "prj_" + "0" * 32


def endpoint(args):  # the provider/billing endpoint: observe reports a logged-in identity; record signs then accepts
    name = args[0]
    if name == "provider-observe":
        print(json.dumps({"ready": True, "records": [{"record_type": "provider_identity", "logged_in": True,
                                                       "account_fingerprint": "f" * 8, "subscription_type": "max",
                                                       "auth_method": "oauth"}]}))
        return 0
    grant = json.loads(sys.stdin.read())
    if "--signature" not in args:
        payload = attest.canonical_json({"purpose": "authenticated_owner_record", "project_id": PROJECT,
                                         "record_type": "billing_attestation",
                                         "record_digest": attest.content_digest(attest.billing_record(grant))})
        print(json.dumps({"ready": True, "signing_payload_b64": base64.b64encode(payload).decode()}))
        return 0
    signature = Path(args[args.index("--signature") + 1]).read_bytes()
    print(json.dumps({"ready": signature.startswith(attest.SIGNATURE_HEAD)}))
    return 0 if signature.startswith(attest.SIGNATURE_HEAD) else 1


inproc._cli_main = endpoint
attest.CLI_RUNNER = inproc._hand_off_cli
attest.ask_yes_no = lambda question: True
attest.sign_in_memory = lambda k, payload, snapshot=None: attest.ssh(
    ["-Y", "sign", "-f", str(k), "-n", attest.NAMESPACE], input=payload, capture_output=True).stdout
project = folder / "project"
project.mkdir()
if not attest.attest_provider(project, key, "claude", None):
    raise SystemExit("not attested")
print("attested")
