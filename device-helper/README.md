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

## Build packages

The repository workflow **Build IVAR Device Helper** packages standalone binaries for Windows, macOS and Linux. After its GitHub Actions run succeeds, open the run and download the matching `ivar-device-helper-*` artifact from **Artifacts**. These are unsigned preview binaries; the operating system may show a security warning until a trusted code-signing identity is configured. The helper still requires the exact allowed origin to be configured before launch.

Run the packaged binary from the folder where you extracted it:

Windows PowerShell:
```powershell
$env:IVAR_DEVICE_ALLOWED_ORIGINS="https://your-ivar-domain.example"
.\\IVARDeviceHelper.exe
```

macOS/Linux:
```bash
export IVAR_DEVICE_ALLOWED_ORIGINS="https://your-ivar-domain.example"
./IVARDeviceHelper
```

## Important platform status

This is a development preview, not yet a signed installer or background service. iPhone/iPad require the separate native iOS companion using Keychain/Secure Enclave; a desktop localhost daemon cannot run on iOS. The iOS project currently has a simulator build check only; a real-device signed distribution build and iPad testing are still required. Do not treat browser-only fingerprinting as equivalent device binding.

## Activation and daily use

1. Install and start this helper on the customer's Windows/macOS/Linux computer before opening IVAR.
2. Set `IVAR_DEVICE_ALLOWED_ORIGINS` to the exact HTTPS origin that the customer uses for IVAR. The helper refuses browser requests from other origins.
3. Sign in as the customer owner. If the platform operator has issued an activation code, open **الترخيص**, enter the code, and activate. The helper signs the one-time activation challenge.
4. After activation, every authenticated API request is signed by the same device key. The signature covers the HTTP method, path, query, timestamp, one-time nonce and SHA-256 of the exact request body, so changing the request body invalidates the proof. A copied login cookie on another computer is not enough to access business data.
5. If the customer moves to a different computer, the platform operator issues a replacement code. The old device key is revoked and the same tenant database remains intact.

The helper is required on every desktop browser that accesses an activated tenant. The same helper key is shared by the OS account across Chrome, Safari, Firefox and other browsers on that computer. Do not copy the keychain entry or the helper's private key to another device.
