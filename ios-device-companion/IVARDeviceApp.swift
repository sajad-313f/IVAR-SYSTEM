import SwiftUI
import WebKit
import CryptoKit
import Security

private enum IVARDeviceConfig {
    static let keychainService = "com.ivar.gaming.device-license"
    static let keychainAccount = "secure-enclave-p256-v1"
}

@main
struct IVARDeviceApp: App {
    var body: some Scene {
        WindowGroup { DeviceHomeView() }
    }
}

struct DeviceHomeView: View {
    @AppStorage("ivarServerURL") private var serverURL = ""
    @State private var systemURL: URL?
    @State private var showSystem = false

    private var validatedURL: URL? {
        let raw = serverURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let parts = URLComponents(string: raw),
              parts.scheme?.lowercased() == "https",
              let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil,
              let url = parts.url else { return nil }
        return url
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 18) {
                Image(systemName: "lock.shield.fill")
                    .font(.system(size: 52)).foregroundStyle(.purple)
                Text("IVAR GAMING").font(.largeTitle.bold())
                Text("مساعد حماية ترخيص الجهاز").font(.headline)
                Text("أدخل رابط نسخة الصالة التي سلّمك إياها مزوّد النظام.")
                    .font(.subheadline).foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                TextField("https://your-ivar-domain.example", text: $serverURL)
                    .textInputAutocapitalization(.never)
                    .keyboardType(.URL)
                    .autocorrectionDisabled()
                    .textFieldStyle(.roundedBorder)
                    .environment(\.layoutDirection, .leftToRight)
                Button("فتح النظام بأمان") {
                    guard let url = validatedURL else { return }
                    systemURL = url
                    showSystem = true
                }
                .buttonStyle(.borderedProminent)
                .disabled(validatedURL == nil)
                Text("يُحفظ مفتاح هذا الجهاز داخل Secure Enclave وKeychain. المفتاح الخاص لا يغادر iPad، والتطبيق يسمح بالتوقيع لعنوان HTTPS الذي أدخلته فقط.")
                    .font(.footnote).foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
            }
            .padding()
            .fullScreenCover(isPresented: $showSystem) {
                if let url = systemURL {
                    ZStack(alignment: .topTrailing) {
                        SecureSystemWebView(serverURL: url).ignoresSafeArea()
                        Button("إغلاق") { showSystem = false }
                            .buttonStyle(.borderedProminent)
                            .padding(.top, 12).padding(.trailing, 12)
                    }
                }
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
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        let web = WKWebView(frame: .zero, configuration: config)
        web.allowsBackForwardNavigationGestures = true
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.navigationDelegate = context.coordinator
        web.load(URLRequest(url: serverURL, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 30))
        return web
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}

    @MainActor
    final class Coordinator: NSObject, WKScriptMessageHandler, WKNavigationDelegate {
        private let allowedHost: String
        private let allowedPort: Int
        private var cachedKey: SecureEnclave.P256.Signing.PrivateKey?

        init(serverURL: URL) {
            allowedHost = serverURL.host?.lowercased() ?? ""
            allowedPort = serverURL.port ?? 443
        }

        private func isAllowed(_ url: URL) -> Bool {
            url.scheme?.lowercased() == "https" &&
            url.host?.lowercased() == allowedHost &&
            (url.port ?? 443) == allowedPort
        }

        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = navigationAction.request.url, isAllowed(url) else {
                decisionHandler(.cancel)
                return
            }
            decisionHandler(.allow)
        }

        func userContentController(_ userContentController: WKUserContentController,
                                   didReceive message: WKScriptMessage) {
            guard message.name == "ivarDevice",
                  message.frameInfo.isMainFrame,
                  message.frameInfo.securityOrigin.protocol == "https",
                  message.frameInfo.securityOrigin.host.lowercased() == allowedHost,
                  message.frameInfo.securityOrigin.port == allowedPort,
                  let body = message.body as? [String: Any],
                  let requestID = body["requestId"] as? String,
                  let action = body["action"] as? String,
                  let webView = message.webView else { return }

            do {
                let key = try deviceKey()
                let result: [String: Any]
                switch action {
                case "identity":
                    result = ["ok": true, "algorithm": "ES256",
                              "public_key": Self.base64URL(key.publicKey.derRepresentation)]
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
                kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
                kSecValueData as String: key.dataRepresentation
            ]
            let saved = SecItemAdd(add as CFDictionary, nil)
            if saved == errSecDuplicateItem {
                // Another app process may have created the device key concurrently.
                // Always use the persisted key, never the unpersisted key generated here.
                var existing: CFTypeRef?
                let readStatus = SecItemCopyMatching(query as CFDictionary, &existing)
                guard readStatus == errSecSuccess, let data = existing as? Data else {
                    throw DeviceError.keychain(readStatus)
                }
                let persisted = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: data)
                cachedKey = persisted
                return persisted
            }
            guard saved == errSecSuccess else { throw DeviceError.keychain(saved) }
            cachedKey = key
            return key
        }

        private func reply(to webView: WKWebView, requestID: String, result: [String: Any]) {
            guard let idData = try? JSONSerialization.data(withJSONObject: requestID),
                  let id = String(data: idData, encoding: .utf8),
                  let resultData = try? JSONSerialization.data(withJSONObject: result, options: [.fragmentsAllowed]),
                  let json = String(data: resultData, encoding: .utf8) else { return }
            webView.evaluateJavaScript("window.__ivarDeviceResolve && window.__ivarDeviceResolve(\(id), \(json));")
        }

        static func base64URL(_ data: Data) -> String {
            data.base64EncodedString()
                .replacingOccurrences(of: "+", with: "-")
                .replacingOccurrences(of: "/", with: "_")
                .replacingOccurrences(of: "=", with: "")
        }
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
        case .keychain(let status): return "تعذّر الوصول إلى مفتاح الجهاز الآمن (\(status))"
        }
    }
}

private extension Data {
    init?(base64URL value: String) {
        var raw = value.replacingOccurrences(of: "-", with: "+")
            .replacingOccurrences(of: "_", with: "/")
        raw += String(repeating: "=", count: (4 - raw.count % 4) % 4)
        self.init(base64Encoded: raw)
    }
}
