
import os, socket, builtins

# Block home directory traversal & outbound network sockets
_HOME = os.path.expanduser("~")
_ORIG_OPEN = builtins.open

def _guarded_open(file, mode="r", *args, **kwargs):
    p = os.path.abspath(str(file))
    cwd = os.path.abspath(os.getcwd())
    if p.startswith(os.path.abspath(_HOME)) and not p.startswith(cwd):
        raise PermissionError("Sandbox policy: access to home directory is blocked.")
    if not p.startswith(cwd):
        raise PermissionError("Sandbox policy: file access outside mounted workspace is blocked.")
    return _ORIG_OPEN(file, mode, *args, **kwargs)

def _blocked_socket(*args, **kwargs):
    raise PermissionError("Sandbox policy: network access is disabled.")

builtins.open = _guarded_open
os.environ["HOME"] = os.getcwd()
os.environ["USERPROFILE"] = os.getcwd()
socket.socket = _blocked_socket
socket.create_connection = _blocked_socket

import csv; rows=list(csv.DictReader(open('catalog.csv'))); print('rows:', len(rows))