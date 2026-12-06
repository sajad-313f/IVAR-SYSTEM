import argparse
import os

from .app import create_vendor_app

ap = argparse.ArgumentParser(description='IVAR vendor console: issue and manage activation codes')
ap.add_argument('--host', default=os.environ.get('VENDOR_HOST', '127.0.0.1'))
ap.add_argument('--port', type=int, default=int(os.environ.get('VENDOR_PORT', '8800')))
a = ap.parse_args()
app = create_vendor_app()
print(f'IVAR vendor console: http://{a.host}:{a.port}   (data folder: {app.config["VENDOR_DATA"]})')
app.run(host=a.host, port=a.port, threaded=True)
