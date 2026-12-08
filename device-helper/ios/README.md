# IVAR Device Companion for iPad

This is the native iPad companion shell that exposes a narrowly scoped signing bridge to the IVAR web interface. It stores a P-256 signing key in Apple's Secure Enclave and persists the opaque key representation in Keychain with `WhenUnlockedThisDeviceOnly` accessibility.

## Build in Xcode

1. On a Mac with Xcode, create a new iOS App project named `IVARDeviceApp` (SwiftUI lifecycle).
2. Set the deployment target to iOS 16 or later and choose a unique bundle identifier owned by the IVAR publisher.
3. Replace the generated app source with `IVARDeviceApp.swift`.
4. Set the default server URL in `@AppStorage` to the production HTTPS origin, or let the customer enter it on first launch.
5. Build and run on a physical iPad with Secure Enclave support. The simulator cannot prove hardware binding.
6. Distribute the signed app through an approved Apple installation channel.

The app only permits HTTPS navigation to the configured host. Its JavaScript bridge accepts messages from the main frame on that same origin only. It supports two operations: return the public key and sign a short server challenge/request. It never returns private key material.

## Important limitations

- Use the IVAR Device app on iPad. Safari on iPad cannot access this native Secure Enclave key or the app's signing bridge. If the customer opens the same account in Safari instead of the IVAR Device app, the server should reject that session as an unrecognized device.
- The source file is provided, but this repository does not contain an Apple-signed IPA, provisioning profile, Xcode project, or App Store/TestFlight distribution. A Mac and the publisher's Apple signing credentials are required to build and distribute it.
- The app is a secure native container for the existing IVAR web interface, not a rewrite of the entire business system into native Swift screens.
- A device restore, Secure Enclave failure, or app/keychain loss may require the platform operator to issue a replacement code. Do not add a key-reset button to the app.
