#!/usr/bin/python3
"""A stand-in for DSM's program, with the three functions that the module uses.

It follows what published scripts say about the real one: values are JSON, an import takes files by their path, one with
a number replaces that certificate and keeps its services, and DSM restarts its web server by itself. What the real one
does beyond that is not known here, so this one takes the strictest case: it takes the files that it is given away, a
default certificate that is imported without "as_default" stops being the default, and a description that is not sent is
cleared. That the web interface follows a new default is an assumption.

Files in /run change its behavior: "refuse" (it refuses an import), "forget" (it says yes and changes nothing), "stuck"
(the web server is not restarted after an import), "garbled" (no answer), "keep-default" (it refuses to change the default),
"die" (it is killed in the middle of an import, and the module with it). /run/calls counts the imports.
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
default = (ARCHIVE / "DEFAULT").read_text()


def make_default(number):
    (ARCHIVE / "DEFAULT").write_text(number)
    for entry in info.values():
        entry["services"] = [service for service in entry["services"] if service != WEB]
    info[number]["services"].append(WEB)


def save(restart):
    (ARCHIVE / "INFO").write_text(json.dumps(info))
    if restart:
        subprocess.run(["systemctl", "--no-block", "restart", "web"], check=True)
    answer({"restart_httpd": restart})


if (api, method) == ("SYNO.Core.Certificate.CRT", "list"):
    answer({"certificates": [{"id": number, "subject": {"common_name": f"cn-{number}"}, **entry, "is_default": number == default}
                             for number, entry in info.items()]})

if (api, method) == ("SYNO.Core.Certificate.CRT", "set"):
    number = values.pop("id")
    if (RUN / "keep-default").exists() or number not in info:
        answer(error=5512)
    info[number]["desc"] = values.pop("desc", "")
    if values.pop("as_default", None) is True:
        make_default(number)
    assert not values, values
    save(True)

assert (api, method) == ("SYNO.Core.Certificate", "import"), (api, method)
with (RUN / "calls").open("a") as calls:
    calls.write("import\n")
if (RUN / "die").exists():
    subprocess.run(["pkill", "--signal", "KILL", "--full", "synology_certificate|AnsiballZ"], check=False)
    raise SystemExit("killed")
files = {name: pathlib.Path(values.pop(key)) for key, name in (("key_tmp", "privkey"), ("cert_tmp", "cert"), ("inter_cert_tmp", "chain")) if key in values}
texts = {"chain": "", **{name: path.read_text() for name, path in files.items()}}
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
    make_default(number)
elif number == default:
    (ARCHIVE / "DEFAULT").write_text(next(other for other in info if other != number))
assert not values, values
for name, text in {**texts, "fullchain": texts["cert"] + texts["chain"]}.items():
    (ARCHIVE / number / f"{name}.pem").write_text(text)
save(bool(info[number]["services"]) and not (RUN / "stuck").exists())
