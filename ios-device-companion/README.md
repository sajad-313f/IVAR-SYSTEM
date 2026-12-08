# IVAR Device — iPad companion

This is a small native iPadOS shell used only to provide hardware-backed device identity to IVAR GAMING. The business UI and data remain on the existing IVAR server; this app does not create a second database.

## Configure and build

1. On a Mac with Xcode 15 or newer, open `IVARDevice.xcodeproj` in this folder.
2. Build and launch the companion. On first use, enter the exact HTTPS address supplied for the customer's IVAR installation; the app pins the HTTPS scheme, host and port for that WebView session.
3. In the target's Signing & Capabilities, select the signing team and set a unique Bundle Identifier if needed.
4. Select an iPad simulator to compile, or a connected iPad to install with the chosen signing identity.
5. For a simulator-only compile:
   ```bash
   xcodebuild -project IVARDevice.xcodeproj -scheme IVARDevice -sdk iphonesimulator -configuration Debug CODE_SIGNING_ALLOWED=NO build
   ```

The app uses a Secure Enclave P-256 signing key. Its opaque key representation is stored in Keychain with `WhenUnlockedThisDeviceOnly`; it is not synced to iCloud or exported. The browser-side JavaScript bridge only receives the public key and signatures. The backend verifies ES256 signatures for activation and subsequent API requests.

## Important behavior and limitations

- The customer must open IVAR inside this companion app. iPadOS Safari cannot access another app's private Secure Enclave key or run a background localhost helper. This is an OS security boundary, not a browser setting.
- The companion restricts web navigation and signing messages to the entered HTTPS origin (scheme, host and port); external hosts are blocked.
- Reinstalling the app, erasing the iPad, or losing the device-only Keychain item can require a replacement activation code.
- The GitHub Actions check compiles only an iPad Simulator build; it does not validate Secure Enclave hardware behavior. The Xcode project and source are included, but no signed IPA is produced by this repository workflow. Building and installing on a physical iPad requires Xcode, an Apple signing identity, and a real-device activation test.
- This is a licensing companion shell, not a claim that the whole IVAR GAMING system has been rewritten as a fully native iPad app.
