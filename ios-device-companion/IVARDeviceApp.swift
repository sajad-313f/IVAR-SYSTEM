import SwiftUI
import WebKit
import CryptoKit
import Security

private enum IVARDeviceConfig {
    // Replace this with the exact HTTPS address used by the customer installation.
    static let serverURL = "https://YOUR-IVAR-DOMAIN.example"
    static let keychainService = "com.ivar.gaming.device-license"
    static let keychainAccount = "secure-enclave-p256-v1"
}

@main
struct IVARDeviceApp: App {
    var body: some Scene {
        WindowGroup {
            DeviceWebView(serverURL: IVARDeviceConfig.serverURL)
                .ignoresSafeArea()
        }
    }
}

struct DeviceWebView: UIViewRepresentable {
    let serverURL: String

    func makeCoordinator() -> Coordinator { Coordinator(serverURL: serverURL) }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.userContentController.add(context.coordinator, name: "ivarDevice")
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        web.allowsBackForwardNavigationGestures = true
        if let url = URL(string: serverURL), url.scheme == "https" {
            web.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData))
        }
        return web
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}
}

@MainActor
final class Coordinator: NSObject, WKNavigationDelegate, WKScriptMessageHandler {
    private let allowedHost: String
    private var cachedKey: SecureEnclave.P256.Signing.PrivateKey?

    init(serverURL: String) {
        self.allowedHost = URL(string: serverURL)?.host ?? ""
    }

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) {
        guard message.name == "ivarDevice",
              message.frameInfo.isMainFrame,
              message.frameInfo.securityOrigin.host == allowedHost,
              let body = message.body as? [String: Any],
              let requestID = body["requestId"] as? String,
              let action = body["action"] as? String,
              let webView = message.webView else { return }

        do {
            let key = try deviceKey()
            let result: [String: Any]
            switch action {
            case "identity":
                result = [
                    "ok": true,
                    "algorithm": "ES256",
                    "public_key": Self.base64URL(key.publicKey.derRepresentation)
                ]
            case "sign":
                guard let encoded = body["message"] as? String,
                      let bytes = Data(base64URL: encoded), !bytes.isEmpty, bytes.count <= 4096 else {
                    throw DeviceError.invalidMessage
                }
                let signature = try key.signature(for: bytes)
                result = ["ok": true, "signature": Self.base64URL(signature.derRepresentation)]
            default:
                throw DeviceError.unsupportedAction
            }
            reply(to: webView, requestID: requestID, result: result)
        } catch {
            reply(to: webView, requestID: requestID,
                  result: ["ok": false, "error": "تعذر استخدام المفتاح الآمن لهذا الجهاز: \(error.localizedDescription)"])
        }
    }

    private func deviceKey() throws -> SecureEnclave.P256.Signing.PrivateKey {
        if let cachedKey { return cachedKey }
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: IVARDeviceConfig.keychainService,
            kSecAttrAccount as String: IVARDeviceConfig.keychainAccount,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne
        ]
        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        if status == errSecSuccess, let data = item as? Data {
            let key = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: data)
            cachedKey = key
            return key
        }
        guard status == errSecItemNotFound else { throw DeviceError.keychain(status) }

        let key = try SecureEnclave.P256.Signing.PrivateKey()
        let add: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: IVARDeviceConfig.keychainService,
            kSecAttrAccount as String: IVARDeviceConfig.keychainAccount,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
            kSecValueData as String: key.dataRepresentation
        ]
        let saved = SecItemAdd(add as CFDictionary, nil)
        guard saved == errSecSuccess || saved == errSecDuplicateItem else {
            throw DeviceError.keychain(saved)
        }
        cachedKey = key
        return key
    }

    private func reply(to webView: WKWebView, requestID: String, result: [String: Any]) {
        guard let idData = try? JSONSerialization.data(withJSONObject: requestID),
              let id = String(data: idData, encoding: .utf8),
              let resultData = try? JSONSerialization.data(withJSONObject: result, options: [.fragmentsAllowed]),
              let json = String(data: resultData, encoding: .utf8) else { return }
        webView.evaluateJavaScript("window.__ivarDeviceResolve(\(id), \(json));")
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url,
              url.scheme == "https",
              url.host == allowedHost else {
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    private static func base64URL(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}

private enum DeviceError: LocalizedError {
    case invalidMessage
    case unsupportedAction
    case keychain(OSStatus)

    var errorDescription: String? {
        switch self {
        case .invalidMessage: return "بيانات التوقيع غير صالحة"
        case .unsupportedAction: return "طلب غير مدعوم"
        case .keychain(let status): return "Keychain status \(status)"
        }
    }
}

private extension Data {
    init?(base64URL value: String) {
        var text = value.replacingOccurrences(of: "-", with: "+")
            .replacingOccurrences(of: "_", with: "/")
        let remainder = text.count % 4
        if remainder != 0 { text += String(repeating: "=", count: 4 - remainder) }
        self.init(base64Encoded: text)
    }
}
