#!/usr/bin/python3
"""A stand-in for DSM's program, with the two functions that the module uses.

It follows what published scripts say about the real one: values are JSON, an import takes files by their path, one with
a number replaces that certificate and keeps its services, and DSM restarts its web server by itself. What the real one
does beyond that is not known here. It takes the files that it is given away, as the strictest case.

Files in /run change its behavior: "refuse" (it refuses an import), "forget" (it says yes and changes nothing), "stuck"
(the web server is not restarted), "garbled" (no answer). /run/calls counts the imports.
"""

import json
import pathlib
import subprocess
import sys

ARCHIVE = pathlib.Path("/usr/syno/etc/certificate/_archive")
RUN = pathlib.Path("/run")
WEB = {"display_name": "DSM Desktop Service", "service": "default", "subscriber": "system"}


def answer(data=None, error=None):
    print(json.dumps({"error": {"code": error}, "success": False} if error else {"data": data, "success": True}, indent=3))
    raise SystemExit(0)


assert sys.argv[1] == "--exec-fastwebapi", sys.argv
given = dict(item.split("=", 1) for item in sys.argv[2:])
api, method, version = (given.pop(key) for key in ("api", "method", "version"))
values = {key: json.loads(value) for key, value in given.items()}
print(f"[Line 255] Exec WebAPI:  api={api}, version={version}, method={method}, runner=")
if (RUN / "garbled").exists():
    raise SystemExit("something else {")
info = json.loads((ARCHIVE / "INFO").read_text())

if (api, method) == ("SYNO.Core.Certificate.CRT", "list"):
    default = (ARCHIVE / "DEFAULT").read_text()
    answer({"certificates": [{"id": number, **entry, "is_default": number == default} for number, entry in info.items()]})

assert (api, method) == ("SYNO.Core.Certificate", "import"), (api, method)
with (RUN / "calls").open("a") as calls:
    calls.write("import\n")
files = {name: pathlib.Path(values.pop(key)) for key, name in (("key_tmp", "privkey"), ("cert_tmp", "cert"), ("inter_cert_tmp", "chain"))}
texts = {name: path.read_text() for name, path in files.items()}
for path in files.values():
    path.unlink()
if (RUN / "refuse").exists():
    answer(error=5510)
if (RUN / "forget").exists():
    answer({"restart_httpd": False})
number = values.pop("id", None)
if number is None:
    number = f"new{len(info)}"
    info[number] = {"services": []}
    (ARCHIVE / number).mkdir(mode=0o700)
elif number not in info:
    answer(error=5511)
info[number]["desc"] = values.pop("desc")
if values.pop("as_default", None) == "true":
    (ARCHIVE / "DEFAULT").write_text(number)
    for entry in info.values():
        entry["services"] = []
    info[number]["services"] = [WEB]
assert not values, values
for name, text in {**texts, "fullchain": texts["cert"] + texts["chain"]}.items():
    (ARCHIVE / number / f"{name}.pem").write_text(text)
(ARCHIVE / "INFO").write_text(json.dumps(info))
restart = bool(info[number]["services"]) and not (RUN / "stuck").exists()
if restart:
    subprocess.run(["systemctl", "--no-block", "restart", "web"], check=True)
answer({"restart_httpd": restart})
