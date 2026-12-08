# IVAR GAMING Device Helper (desktop preview)

This companion is the desktop proof-of-possession component for Windows, macOS and Linux. It creates one Ed25519 key per OS user and stores the private key in the operating system credential vault via Python Keyring. The browser receives only the public key and signatures; the private key is never sent to the website.

## Requirements

- Python 3.10+
- Windows Credential Manager, macOS Keychain, or Linux Secret Service (a secure keyring backend; the helper refuses to run without one)
- HTTPS origin for the IVAR GAMING server

## Install

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
```

Set the exact origin allowed to call the local helper. Do not include a path or trailing slash.

Windows PowerShell:
```powershell
$env:IVAR_DEVICE_ALLOWED_ORIGINS="https://your-ivar-domain.example"
python ivar_device_helper.py
```

macOS/Linux:
```bash
export IVAR_DEVICE_ALLOWED_ORIGINS="https://your-ivar-domain.example"
python3 ivar_device_helper.py
```

The helper binds only to 127.0.0.1:38471. It exposes:
- GET /v1/identity — public Ed25519 key
- POST /v1/sign — signs a server-provided challenge message

The service does not collect serial numbers, MAC addresses, files, or browsing data. It does not expose a reset/delete-key endpoint. If the OS credential vault is reset or the OS is reinstalled, issue a replacement activation code through the platform console.

## Important platform status

This desktop helper is a development preview, not yet a signed installer or background service. iPhone/iPad require a separate native iOS companion using Keychain/Secure Enclave and an associated-domain handoff; a desktop localhost daemon cannot run on iOS. Do not treat browser-only fingerprinting as equivalent device binding.
