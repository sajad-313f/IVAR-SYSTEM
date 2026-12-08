import SwiftUI
import WebKit
import CryptoKit
import Security

private let keychainService = "com.ivar.gaming.device"
private let keychainAccount = "secure-enclave-p256-v1"

@main
struct IVARDeviceApp: App {
    var body: some Scene {
        WindowGroup { DeviceHomeView() }
    }
}

struct DeviceHomeView: View {
    @AppStorage("ivarServerURL") private var serverURL = "https://your-ivar-domain.example"
    @State private var systemURL: URL?\n    @State private var showSystem = false

    var body: some View {
        NavigationStack {
            VStack(spacing: 16) {
                Image(systemName: "lock.shield.fill").font(.system(size: 48)).foregroundStyle(.purple)
                Text("IVAR GAMING").font(.largeTitle.bold())
                Text("مساعد حماية ترخيص الجهاز").font(.headline)
                TextField("رابط خادم IVAR", text: $serverURL)
                    .textInputAutocapitalization(.never).keyboardType(.URL).autocorrectionDisabled()
                    .textFieldStyle(.roundedBorder).environment(\.layoutDirection, .leftToRight)
                Button("فتح النظام بأمان") {
                    let trimmed = serverURL.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard let url = URL(string: trimmed), url.scheme == "https", url.host != nil else { return }
                    systemURL = url\n                    showSystem = true
                }.buttonStyle(.borderedProminent).disabled(serverURL.isEmpty)
                Text("يُحفظ مفتاح الجهاز داخل Secure Enclave وKeychain الخاص بهذا iPad. لا يغادر المفتاح الخاص الجهاز.")
                    .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
            }.padding()
            .navigationDestination(item: $openURL) { url in
                SecureSystemWebView(serverURL: url)
                    .ignoresSafeArea()
                    .navigationBarBackButtonHidden(false)
            }
        }
    }
}

struct SecureSystemWebView: UIViewRepresentable {
    let serverURL: URL
    func makeCoordinator() -> Coordinator { Coordinator(serverURL: serverURL) }

    func makeUIView(context: Context) -> WKWebView {
        let controller = WKUserContentController()
        controller.add(context.coordinator, name: "ivarDevice")
        let config = WKWebViewConfiguration()
        config.userContentController = controller
        let web = WKWebView(frame: .zero, configuration: config)
        web.allowsBackForwardNavigationGestures = true
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.navigationDelegate = context.coordinator
        web.load(URLRequest(url: serverURL, cachePolicy: .useProtocolCachePolicy, timeoutInterval: 30))
        context.coordinator.webView = web
        return web
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}

    final class Coordinator: NSObject, WKScriptMessageHandler, WKNavigationDelegate {
        let serverURL: URL
        weak var webView: WKWebView?
        init(serverURL: URL) { self.serverURL = serverURL }

        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = navigationAction.request.url,
                  url.scheme == "https", url.host == serverURL.host else {
                decisionHandler(.cancel); return
            }
            decisionHandler(.allow)
        }

        func userContentController(_ userContentController: WKUserContentController,
                                   didReceive message: WKScriptMessage) {
            guard message.frameInfo.isMainFrame,
                  message.frameInfo.securityOrigin.protocol == "https",
                  message.frameInfo.securityOrigin.host == serverURL.host,
                  let body = message.body as? [String: Any],
                  let requestID = body["requestId"] as? String,
                  let action = body["action"] as? String else { return }

            DispatchQueue.global(qos: .userInitiated).async {
                let result: [String: Any]
                do {
                    let key = try self.loadOrCreateKey()
                    switch action {
                    case "identity":
                        result = ["ok": true, "algorithm": "ES256",
                                  "public_key": Self.b64url(key.publicKey.derRepresentation)]
                    case "sign":
                        guard let encoded = body["message"] as? String,
                              let data = Self.decodeB64url(encoded), !data.isEmpty, data.count <= 4096 else {
                            throw DeviceError.invalidMessage
                        }
                        let signature = try key.signature(for: data)
                        result = ["ok": true, "signature": Self.b64url(signature.derRepresentation)]
                    default:
                        throw DeviceError.invalidAction
                    }
                } catch {
                    result = ["ok": false, "error": error.localizedDescription]
                }
                DispatchQueue.main.async {
                    guard let web = self.webView,
                          let idData = try? JSONSerialization.data(withJSONObject: requestID),
                          let idJSON = String(data: idData, encoding: .utf8),
                          let resultData = try? JSONSerialization.data(withJSONObject: result),
                          let resultJSON = String(data: resultData, encoding: .utf8) else { return }
                    web.evaluateJavaScript("window.__ivarDeviceResolve && window.__ivarDeviceResolve(\(idJSON), \(resultJSON));")
                }
            }
        }

        private func loadOrCreateKey() throws -> SecureEnclave.P256.Signing.PrivateKey {
            if let saved = try loadKeyData() {
                return try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: saved)
            }
            let key = try SecureEnclave.P256.Signing.PrivateKey()
            try saveKeyData(key.dataRepresentation)
            return key
        }

        private func loadKeyData() throws -> Data? {
            let query: [String: Any] = [
                kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: keychainService,
                kSecAttrAccount as String: keychainAccount,
                kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
                kSecReturnData as String: true,
                kSecMatchLimit as String: kSecMatchLimitOne
            ]
            var item: CFTypeRef?
            let status = SecItemCopyMatching(query as CFDictionary, &item)
            if status == errSecItemNotFound { return nil }
            guard status == errSecSuccess, let data = item as? Data else {
                throw DeviceError.keychain(status)
            }
            return data
        }

        private func saveKeyData(_ data: Data) throws {
            let query: [String: Any] = [
                kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: keychainService,
                kSecAttrAccount as String: keychainAccount,
                kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
                kSecValueData as String: data
            ]
            let status = SecItemAdd(query as CFDictionary, nil)
            guard status == errSecSuccess else { throw DeviceError.keychain(status) }
        }

        static func b64url(_ data: Data) -> String {
            data.base64EncodedString().replacingOccurrences(of: "+", with: "-")
                .replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
        }

        static func decodeB64url(_ value: String) -> Data? {
            var raw = value.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
            raw += String(repeating: "=", count: (4 - raw.count % 4) % 4)
            return Data(base64Encoded: raw)
        }
    }
}

enum DeviceError: LocalizedError {
    case invalidMessage
    case invalidAction
    case keychain(OSStatus)
    var errorDescription: String? {
        switch self {
        case .invalidMessage: return "بيانات التوقيع غير صالحة"
        case .invalidAction: return "طلب غير معروف"
        case .keychain(let status): return "تعذّر الوصول إلى مفتاح الجهاز الآمن (\(status))"
        }
    }
}
