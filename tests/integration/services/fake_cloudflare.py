"""A stand-in for the few Cloudflare API calls that certbot's DNS plugin makes.

It accepts one token, keeps TXT records in memory, and logs each change without the token.
"""

import http.server
import json
import os
import urllib.parse

TOKEN = os.environ["FAKE_TOKEN"]
ZONES = [{"id": "zone1", "name": "example.com"}, {"id": "zone2", "name": "example.net"}]
# While this file exists, the API does not know the second zone: its names cannot be validated.
REFUSE = "/tmp/refuse-example.net"
RECORDS = {}


class Handler(http.server.BaseHTTPRequestHandler):
    def answer(self, result, status=200, errors=()):
        body = {"success": status == 200, "errors": list(errors), "messages": [], "result": result}
        if isinstance(result, list):
            body["result_info"] = {"page": 1, "per_page": 20, "count": len(result), "total_count": len(result), "total_pages": 1}
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_request(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else {}
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self.answer(None, 403, [{"code": 9109, "message": "Invalid access token"}])
        url = urllib.parse.urlsplit(self.path)
        query = {key: values[0] for key, values in urllib.parse.parse_qs(url.query).items()}
        parts = url.path.strip("/").split("/")
        page = int(query.get("page", "1"))
        zones = ZONES[:1] if os.path.exists(REFUSE) else ZONES
        if parts == ["zones"]:
            return self.answer([zone for zone in zones if query.get("name") == zone["name"] and page == 1])
        if parts[:3] not in [["zones", zone["id"], "dns_records"] for zone in zones]:
            return self.answer(None, 404, [{"code": 7003, "message": "No route"}])
        if self.command == "POST":
            record = {**body, "id": f"record{len(RECORDS) + 1}"}
            RECORDS[record["id"]] = record
            print("ADD", record["type"], record["name"], flush=True)
            return self.answer(record)
        if self.command == "DELETE":
            record = RECORDS.pop(parts[3])
            print("DELETE", record["type"], record["name"], flush=True)
            return self.answer({"id": record["id"]})
        name, content = query.get("name.exact"), query.get("content.exact")
        found = [r for r in RECORDS.values() if r["name"] == name and r["content"] == content]
        return self.answer(found if page == 1 else [])

    do_GET = do_POST = do_DELETE = handle_request

    def log_message(self, *args):
        pass


http.server.ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
