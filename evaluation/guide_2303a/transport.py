"""TLS-only availability check for the two approved domains. No HTTP or credentials."""
import socket
import ssl
import sys
from ..guide_2303 import EXPECTED
from urllib.parse import urlsplit


def check():
    context = ssl.create_default_context()
    ready = True
    for _, endpoint, model in EXPECTED.values():
        domain = urlsplit(endpoint).hostname
        try:
            with socket.create_connection((domain,443),timeout=8) as tcp:
                with context.wrap_socket(tcp,server_hostname=domain) as conn:
                    print(model,conn.version())
        except OSError as e:
            print(model,type(e).__name__,getattr(e,"errno",None))
            ready = False
    return ready


if __name__=="__main__":
    sys.exit(0 if check() else 1)
