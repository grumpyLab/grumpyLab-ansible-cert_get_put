#!/usr/bin/python
# Copyright 2026 jdkelleher
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: certificate_files
short_description: Install one certificate's files as a unit that can be rolled back
description:
  - Writes a set of files, and keeps the set it replaced in I(backup_dir).
  - A new set stays pending until it is committed or rolled back. A run that was
    interrupted before the service reload is therefore noticed by the next run.
options:
  state:
    description:
      - V(present) installs I(files) and leaves them pending when anything changed.
      - V(committed) accepts the pending files.
      - V(rolled_back) restores the previous files.
    type: str
    choices: [present, committed, rolled_back]
    default: present
  backup_dir:
    description: Directory for the previous files, private to root. Its parent must exist.
    type: path
    required: true
  files:
    description: Files to install. Required with O(state=present).
    type: list
    elements: dict
    suboptions:
      path:
        description: Destination. Its directory must exist.
        type: path
        required: true
      content:
        description: Full text of the file.
        type: str
        required: true
      owner:
        description: Owning user.
        type: str
        required: true
      group:
        description: Owning group.
        type: str
        required: true
      mode:
        description: Octal permissions, as a string.
        type: str
        required: true
  keep_first:
    description: With O(state=rolled_back), refuse when a file did not exist before, instead of removing it.
    type: bool
    default: false
attributes:
  check_mode:
    description: Reports whether files would change, and writes nothing.
    support: full
author:
  - jdkelleher (@jdkelleher)
"""

EXAMPLES = r"""
- name: Install a certificate and its key
  jdkelleher.cert_get_put.certificate_files:
    backup_dir: /var/lib/cert_get_put/installed/www
    files:
      - path: /etc/ssl/www/fullchain.pem
        content: "{{ fullchain }}"
        owner: root
        group: root
        mode: "0644"
  no_log: true
"""

RETURN = r"""
pending:
  description: Whether installed files still wait for a service reload and a commit.
  type: bool
  returned: success
paths:
  description: Files that were written, restored or removed.
  type: list
  elements: str
  returned: success
"""

import grp
import json
import os
import pwd
import shutil
import stat
import tempfile

from ansible.module_utils.basic import AnsibleModule


class InstallError(Exception):
    """A problem to report; the text never includes file contents."""


def read(path):
    with open(path, "rb") as handle:
        return handle.read()


def write(module, path, data, uid, gid, mode):
    """Replace a file in one step. The new file is private until its owner and mode are set."""
    descriptor, temporary = tempfile.mkstemp(prefix=".cert_get_put-", dir=os.path.dirname(path))
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            os.fchown(handle.fileno(), uid, gid)
            os.fchmod(handle.fileno(), mode)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise
    module.set_default_selinux_context(path, False)


def current(path):
    """Return (data, uid, gid, mode) of a regular file, or None when there is none."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise InstallError(f"{path} is not a regular file; it is not replaced")
    return read(path), info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)


class Backup:
    """The files replaced by the last install, and whether that install is still pending."""

    def __init__(self, module, directory):
        self.module = module
        self.directory = directory
        self.previous = os.path.join(directory, "previous")
        self.manifest_path = os.path.join(self.previous, "manifest.json")
        self.marker = os.path.join(directory, "pending")

    @property
    def pending(self):
        return os.path.exists(self.marker)

    def manifest(self):
        try:
            return json.loads(read(self.manifest_path))
        except FileNotFoundError:
            return []

    def _store(self, directory, items, paths):
        for path in paths:
            state = current(path)
            item = {"path": path, "backup": None}
            if state:
                data, uid, gid, mode = state
                item.update(backup=str(len(items)), uid=uid, gid=gid, mode=mode)
                write(self.module, os.path.join(directory, item["backup"]), data, os.getuid(), os.getgid(), 0o600)
            items.append(item)
        text = json.dumps(items, indent=2).encode()
        write(self.module, os.path.join(directory, "manifest.json"), text, os.getuid(), os.getgid(), 0o600)

    def begin(self, paths):
        """Save the files about to be replaced, then mark the install as pending."""
        os.makedirs(self.directory, mode=0o700, exist_ok=True)
        if self.pending:
            # The backup holds the last files a service accepted: keep those, and
            # only add paths that the interrupted install did not have.
            items = self.manifest()
            known = {item["path"] for item in items}
            self._store(self.previous, items, [path for path in paths if path not in known])
            return
        staging = self.previous + ".new"
        shutil.rmtree(staging, ignore_errors=True)
        os.mkdir(staging, 0o700)
        self._store(staging, [], paths)
        shutil.rmtree(self.previous, ignore_errors=True)
        os.rename(staging, self.previous)
        write(self.module, self.marker, b"", os.getuid(), os.getgid(), 0o600)

    def commit(self):
        if not self.pending:
            return False
        os.unlink(self.marker)
        return True

    def restore(self, keep_first=False, dry_run=False):
        items = self.manifest()
        if not items:
            raise InstallError("there are no previous files to restore")
        first = [item["path"] for item in items if item["backup"] is None]
        if keep_first and first:
            raise InstallError("there was no earlier version of: " + ", ".join(first))
        paths = []
        for item in items:
            path = item["path"]
            now = current(path)
            if item["backup"] is None:
                if now is None:
                    continue
                if not dry_run:
                    os.unlink(path)
            else:
                before = (read(os.path.join(self.previous, item["backup"])), item["uid"], item["gid"], item["mode"])
                if now == before:
                    continue
                if not dry_run:
                    write(self.module, path, *before)
            paths.append(path)
        if not dry_run:
            self.commit()
        return paths


def wanted_files(files):
    result = []
    for item in files:
        try:
            uid = pwd.getpwnam(item["owner"]).pw_uid
        except KeyError:
            raise InstallError(f"user '{item['owner']}' for {item['path']} does not exist") from None
        try:
            gid = grp.getgrnam(item["group"]).gr_gid
        except KeyError:
            raise InstallError(f"group '{item['group']}' for {item['path']} does not exist") from None
        result.append((item["path"], (item["content"].encode(), uid, gid, int(item["mode"], 8))))
    return result


def install(module, backup, files):
    wanted = wanted_files(files)
    changes = [(path, state) for path, state in wanted if current(path) != state]
    paths = [path for path, state in changes]
    if not changes or module.check_mode:
        return paths, backup.pending or bool(changes)
    for path in paths:
        if not os.path.isdir(os.path.dirname(path)):
            raise InstallError(f"the directory of {path} does not exist; list it under 'directories'")
    backup.begin([path for path, state in wanted])
    try:
        for path, state in changes:
            write(module, path, *state)
    except OSError as error:
        backup.restore()
        raise InstallError(f"could not write {path} ({error.strerror}); the previous files were restored") from None
    return paths, True


def main():
    module = AnsibleModule(
        argument_spec={
            "state": {"type": "str", "choices": ["present", "committed", "rolled_back"], "default": "present"},
            "backup_dir": {"type": "path", "required": True},
            "files": {
                "type": "list",
                "elements": "dict",
                "options": {
                    "path": {"type": "path", "required": True},
                    "content": {"type": "str", "required": True, "no_log": True},
                    "owner": {"type": "str", "required": True},
                    "group": {"type": "str", "required": True},
                    "mode": {"type": "str", "required": True},
                },
            },
            "keep_first": {"type": "bool", "default": False},
        },
        required_if=[("state", "present", ("files",))],
        supports_check_mode=True,
    )
    os.umask(0o077)
    params = module.params
    backup = Backup(module, params["backup_dir"])
    try:
        if params["state"] == "present":
            paths, pending = install(module, backup, params["files"])
            module.exit_json(changed=bool(paths), paths=paths, pending=pending)
        if params["state"] == "committed":
            changed = backup.pending if module.check_mode else backup.commit()
            module.exit_json(changed=changed, paths=[], pending=False)
        paths = backup.restore(params["keep_first"], dry_run=module.check_mode)
        module.exit_json(changed=bool(paths), paths=paths, pending=False)
    except InstallError as error:
        module.fail_json(msg=str(error))
    except OSError as error:
        module.fail_json(msg=f"{error.strerror}: {error.filename}")


if __name__ == "__main__":
    main()
