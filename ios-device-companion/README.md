# IVAR Device — iPad companion source

This is a small native iPadOS shell used only to provide hardware-backed device identity to the IVAR GAMING web system. The business UI and data remain on the existing IVAR server; this app does not create a second database.

## Build with Xcode

1. On a Mac with Xcode 15 or newer, create a new **iOS App** project named `IVARDevice` using SwiftUI.
2. Set the deployment target to iOS/iPadOS 16 or newer.
3. Replace the generated app source with `IVARDeviceApp.swift`.
4. Change `IVARDeviceConfig.serverURL` to the exact HTTPS URL of the customer's IVAR installation.
5. Set a unique Bundle Identifier and select the customer's signing team.
6. Build and install on the iPad.

The app uses a Secure Enclave P-256 signing key. Its opaque key representation is stored in Keychain with `AfterFirstUnlockThisDeviceOnly`; it is not synced to iCloud or exported. The browser-side JavaScript bridge only receives the public key and signatures.

## Important behavior

- The iPad customer must open IVAR inside this companion app. iPadOS Safari cannot access another app's private Secure Enclave key or run a background localhost helper. This is an OS security boundary, not a browser setting.
- The companion restricts web navigation to the configured HTTPS host.
- Reinstalling the app, erasing the iPad, or losing the device-only Keychain item can require a replacement activation code.
- The project source is not a signed IPA. Building and installing it requires Xcode and an Apple signing identity. Do not distribute an unsigned build or promise Safari activation.
- This is a licensing companion shell, not a claim that the whole IVAR GAMING system has been rewritten as a fully native iPad app.
