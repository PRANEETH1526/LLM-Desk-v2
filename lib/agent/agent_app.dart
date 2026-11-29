// Production-Grade Mobile Agent UI for LLM-Desk.
// Designed for autonomous AI coding agent workflows (Cursor / Linear / Replit / Vercel v0 style):
// - Palette: Obsidian #09090E, Elevated Surface #13121B, Soft Glass Border #222030,
//            Vibrant Violet #7C5CFC, Live Mint #00E5A3, Sunset Coral #FF4D6D, Tool Amber #FFB020.
// - Typography: Bespoke typography hierarchy with system fallbacks (SF Pro / Inter / Roboto / JetBrains Mono / Consolas).
import 'dart:async';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:gpt_markdown/gpt_markdown.dart';

import 'agent_api.dart';
import 'attachment_picker.dart';
import 'sse_common.dart';

// ---------------------------------------------------------------------------
// Design System & Production Aesthetics Palette
// ---------------------------------------------------------------------------
abstract class AgentTheme {
  static const bg = Color(0xFF09090E);
  static const surface = Color(0xFF13121B);
  static const surfaceElevated = Color(0xFF1B1927);
  static const surfaceBorder = Color(0xFF222030);
  static const surfaceHover = Color(0xFF262337);
  static const receiptSurface = Color(0xFF0E0D16);
  static const codeBg = Color(0xFF060509);

  static const textPrimary = Color(0xFFF7F6FB);
  static const textSecondary = Color(0xFFB8B4D2);
  static const textMuted = Color(0xFF7B7696);

  static const primary = Color(0xFF7C5CFC);
  static const primaryHover = Color(0xFF8F73FF);
  static const primaryGlow = Color(0x337C5CFC);

  static const actionAmber = Color(0xFFFFB020);
  static const actionAmberGlow = Color(0x22FFB020);

  static const success = Color(0xFF00E5A3);
  static const successGlow = Color(0x2200E5A3);

  static const error = Color(0xFFFF4D6D);
  static const errorBg = Color(0xFF230E14);

  // Font Family Fallback Stacks
  static const List<String> sansFonts = [
    'Inter',
    '-apple-system',
    'BlinkMacSystemFont',
    'SF Pro Text',
    'SF Pro Display',
    'Segoe UI',
    'Roboto',
    'Helvetica Neue',
    'Arial',
    'sans-serif',
  ];

  static const List<String> monoFonts = [
    'JetBrains Mono',
    'Fira Code',
    'Consolas',
    'Liberation Mono',
    'Menlo',
    'Monaco',
    'Courier New',
    'monospace',
  ];
}

// ---------------------------------------------------------------------------
// Bespoke Typography System
// ---------------------------------------------------------------------------
abstract class AgentTypography {
  static TextStyle fontSans({
    double fontSize = 14,
    FontWeight fontWeight = FontWeight.w400,
    Color color = AgentTheme.textPrimary,
    double? height,
    double? letterSpacing,
  }) {
    return TextStyle(
      fontFamilyFallback: AgentTheme.sansFonts,
      fontSize: fontSize,
      fontWeight: fontWeight,
      color: color,
      height: height,
      letterSpacing: letterSpacing,
    );
  }

  static TextStyle fontMono({
    double fontSize = 13,
    FontWeight fontWeight = FontWeight.w400,
    Color color = AgentTheme.textPrimary,
    double? height,
    double? letterSpacing,
  }) {
    return TextStyle(
      fontFamilyFallback: AgentTheme.monoFonts,
      fontSize: fontSize,
      fontWeight: fontWeight,
      color: color,
      height: height,
      letterSpacing: letterSpacing,
    );
  }
}

class AgentApp extends StatelessWidget {
  const AgentApp({super.key});

  @override
  Widget build(BuildContext context) {
    final baseTheme = ThemeData.dark(useMaterial3: true);

    return MaterialApp(
      title: 'LLM Desk Agent',
      debugShowCheckedModeBanner: false,
      theme: baseTheme.copyWith(
        scaffoldBackgroundColor: AgentTheme.bg,
        colorScheme: const ColorScheme.dark(
          surface: AgentTheme.surface,
          primary: AgentTheme.primary,
          secondary: AgentTheme.actionAmber,
          onSurface: AgentTheme.textPrimary,
          onPrimary: Colors.white,
          error: AgentTheme.error,
        ),
        appBarTheme: AppBarTheme(
          backgroundColor: AgentTheme.surface,
          elevation: 0,
          scrolledUnderElevation: 0,
          centerTitle: false,
          titleTextStyle: AgentTypography.fontSans(
            fontSize: 16,
            fontWeight: FontWeight.w600,
            color: AgentTheme.textPrimary,
          ),
          iconTheme: const IconThemeData(color: AgentTheme.textPrimary),
        ),
      ),
      home: const RootGate(),
    );
  }
}

// ---------------------------------------------------------------------------
// Root gate: silent device-account auth, then the tabbed shell. No login page.
// ---------------------------------------------------------------------------
/// Owns the single [AgentApi]. On first launch it silently provisions a device
/// account (stored in secure storage) and logs in; on later launches it logs
/// back in with the stored credentials. The user never sees a login screen.
class RootGate extends StatefulWidget {
  const RootGate({super.key});
  @override
  State<RootGate> createState() => _RootGateState();
}

class _RootGateState extends State<RootGate> {
  static const _storage = FlutterSecureStorage();
  static const _kEmail = 'device_email';
  static const _kPassword = 'device_password';
  static const _kBaseUrl = 'backend_base_url';

  /// Build-time default, e.g. `--dart-define=BACKEND_URL=https://api.example.com`.
  /// Empty when not provided.
  static const _envBaseUrl = String.fromEnvironment('BACKEND_URL');

  /// Debug-only convenience default so the emulator + a local backend work with
  /// no configuration. Never used in release builds — those require an explicit
  /// URL (via the setup screen or a --dart-define default).
  static String get _debugDefaultBaseUrl =>
      defaultTargetPlatform == TargetPlatform.android
          ? 'http://10.0.2.2:8000' // Android emulator loopback to the host.
          : 'http://127.0.0.1:8000';

  // baseUrl is filled in by _bootstrap once resolved from storage / config.
  final AgentApi _api = AgentApi('');

  bool _ready = false;
  bool _needsUrl = false; // release build with no configured backend URL yet
  String? _error;

  @override
  void initState() {
    super.initState();
    _bootstrap();
  }

  String _rand(int bytes) {
    final r = Random.secure();
    return List.generate(bytes, (_) => r.nextInt(256).toRadixString(16).padLeft(2, '0'))
        .join();
  }

  /// Resolve the backend URL.
  ///
  /// Release: the URL comes ONLY from `--dart-define=BACKEND_URL`. No saved
  /// override (no in-app editor ships to users) and no localhost fallback — a
  /// misconfigured build returns null so the UI shows a plain error.
  ///
  /// Debug/profile: a saved dev override wins, then the build-time default, then
  /// the localhost convenience default, so a developer's device just works.
  Future<String?> _resolveBaseUrl() async {
    if (kReleaseMode) {
      return _envBaseUrl.trim().isNotEmpty ? _envBaseUrl.trim() : null;
    }
    final stored = await _storage.read(key: _kBaseUrl);
    if (stored != null && stored.trim().isNotEmpty) return stored.trim();
    if (_envBaseUrl.trim().isNotEmpty) return _envBaseUrl.trim();
    return _debugDefaultBaseUrl;
  }

  /// Persist a user-entered backend URL and re-run the connect flow against it.
  Future<void> _saveBaseUrl(String url) async {
    await _storage.write(key: _kBaseUrl, value: url.trim());
    await _bootstrap();
  }

  Future<void> _bootstrap() async {
    setState(() {
      _ready = false;
      _error = null;
      _needsUrl = false;
    });
    try {
      final base = await _resolveBaseUrl();
      if (base == null) {
        if (mounted) setState(() => _needsUrl = true);
        return;
      }
      _api.baseUrl = base;

      var email = await _storage.read(key: _kEmail);
      var password = await _storage.read(key: _kPassword);

      if (email != null && password != null) {
        // Returning device: log back in. If the account vanished server-side,
        // fall through to re-register with the same stored identity.
        try {
          await _api.login(email, password);
        } catch (_) {
          await _api.register(email, password);
        }
      } else {
        // First launch: mint a device account and remember it. Uses
        // example.com because the backend's email validator rejects reserved
        // TLDs like .local.
        email = 'device-${_rand(6)}@example.com';
        password = _rand(24);
        await _api.register(email, password);
        await _storage.write(key: _kEmail, value: email);
        await _storage.write(key: _kPassword, value: password);
      }
      if (mounted) setState(() => _ready = true);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    // No backend configured (release: BACKEND_URL missing at build time).
    if (_needsUrl) {
      // Real users never see the URL editor; the detailed screen is dev-only.
      return kReleaseMode
          ? const CantConnectScreen(onRetry: null)
          : ServerUrlScreen(
              title: 'Connect to your backend',
              subtitle:
                  'Enter the URL of your deployed backend (e.g. https://your-app.example.com) to get started.',
              initialUrl: '',
              onSubmit: _saveBaseUrl,
            );
    }
    // Connect failed. In release show a plain, actionable message; in dev show
    // the URL editor so a wrong/unreachable URL can be fixed on the spot.
    if (_error != null) {
      return kReleaseMode
          ? CantConnectScreen(onRetry: _bootstrap)
          : ServerUrlScreen(
              title: 'Can’t reach the server',
              subtitle: _error!,
              initialUrl: _api.baseUrl,
              isError: true,
              onSubmit: _saveBaseUrl,
              onRetry: _bootstrap,
            );
    }
    if (!_ready) {
      return const Scaffold(
        backgroundColor: AgentTheme.bg,
        body: Center(
          child: CircularProgressIndicator(
            valueColor: AlwaysStoppedAnimation<Color>(AgentTheme.primaryHover),
          ),
        ),
      );
    }
    return MainShell(api: _api, onReconfigure: _saveBaseUrl);
  }
}

// ---------------------------------------------------------------------------
// Backend URL entry — first-run setup and connect-failure recovery.
// ---------------------------------------------------------------------------
/// Prompts for the backend base URL. Used by [RootGate] both on first run (when
/// a release build has no configured URL) and on connect failure (so a wrong or
/// unreachable URL can be corrected without reinstalling).
class ServerUrlScreen extends StatefulWidget {
  final String title;
  final String subtitle;
  final String initialUrl;
  final bool isError;

  /// Persist the entered URL and reconnect.
  final Future<void> Function(String url) onSubmit;

  /// Retry with the currently stored URL (shown as a secondary action on errors).
  final Future<void> Function()? onRetry;

  const ServerUrlScreen({
    super.key,
    required this.title,
    required this.subtitle,
    required this.initialUrl,
    required this.onSubmit,
    this.isError = false,
    this.onRetry,
  });

  @override
  State<ServerUrlScreen> createState() => _ServerUrlScreenState();
}

class _ServerUrlScreenState extends State<ServerUrlScreen> {
  late final _url = TextEditingController(text: widget.initialUrl);
  String? _validationError;
  bool _busy = false;

  @override
  void dispose() {
    _url.dispose();
    super.dispose();
  }

  /// Accept only absolute http(s) URLs with a host. Guards against typos that
  /// would otherwise surface as a confusing network error later.
  String? _validate(String raw) {
    final text = raw.trim();
    if (text.isEmpty) return 'Enter a backend URL';
    final uri = Uri.tryParse(text);
    if (uri == null || !uri.hasScheme || uri.host.isEmpty) {
      return 'Enter a full URL, including http:// or https://';
    }
    if (uri.scheme != 'http' && uri.scheme != 'https') {
      return 'URL must start with http:// or https://';
    }
    return null;
  }

  Future<void> _submit() async {
    final err = _validate(_url.text);
    if (err != null) {
      setState(() => _validationError = err);
      return;
    }
    setState(() {
      _validationError = null;
      _busy = true;
    });
    // onSubmit re-runs the RootGate bootstrap, which rebuilds and replaces this
    // screen; guard the setState in case this widget is already gone.
    await widget.onSubmit(_url.text.trim());
    if (mounted) setState(() => _busy = false);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AgentTheme.bg,
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(28),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Icon(
                    widget.isError
                        ? Icons.cloud_off_rounded
                        : Icons.dns_rounded,
                    size: 42,
                    color: AgentTheme.textMuted,
                  ),
                  const SizedBox(height: 16),
                  Text(
                    widget.title,
                    textAlign: TextAlign.center,
                    style: AgentTypography.fontSans(
                        color: AgentTheme.textPrimary,
                        fontSize: 16,
                        fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    widget.subtitle,
                    textAlign: TextAlign.center,
                    style: AgentTypography.fontSans(
                        color: AgentTheme.textMuted, fontSize: 12.5, height: 1.4),
                  ),
                  const SizedBox(height: 20),
                  _devField(
                    controller: _url,
                    label: 'Backend URL',
                    hint: 'https://your-app.example.com',
                    prefixIcon: Icons.link_rounded,
                  ),
                  if (_validationError != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Text(
                        _validationError!,
                        style: AgentTypography.fontSans(
                            color: AgentTheme.error, fontSize: 12),
                      ),
                    ),
                  const SizedBox(height: 16),
                  _devButton(
                    onPressed: _busy ? null : _submit,
                    text: widget.isError ? 'Save & reconnect' : 'Connect',
                    icon: Icons.arrow_forward_rounded,
                    busy: _busy,
                  ),
                  if (widget.onRetry != null) ...[
                    const SizedBox(height: 10),
                    Center(
                      child: TextButton.icon(
                        onPressed: _busy
                            ? null
                            : () async {
                                setState(() => _busy = true);
                                await widget.onRetry!();
                                if (mounted) setState(() => _busy = false);
                              },
                        style: TextButton.styleFrom(
                            foregroundColor: AgentTheme.textMuted),
                        icon: const Icon(Icons.refresh_rounded, size: 18),
                        label: Text('Retry current URL',
                            style: AgentTypography.fontSans(
                                fontWeight: FontWeight.w600, fontSize: 13)),
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Plain connect-failure screen shown to real users (release builds). Exposes
// nothing technical — no URL field, no scheme warnings — just a retry.
// ---------------------------------------------------------------------------
class CantConnectScreen extends StatelessWidget {
  /// Retry the connect flow. Null hides the button (e.g. a misconfigured build
  /// where retrying can't help until a fixed build ships).
  final Future<void> Function()? onRetry;
  const CantConnectScreen({super.key, required this.onRetry});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AgentTheme.bg,
      body: SafeArea(
        child: Center(
          child: Padding(
            padding: const EdgeInsets.all(28),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.cloud_off_rounded,
                    size: 42, color: AgentTheme.textMuted),
                const SizedBox(height: 16),
                Text(
                  'Can’t connect right now',
                  style: AgentTypography.fontSans(
                      color: AgentTheme.textPrimary,
                      fontSize: 16,
                      fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 8),
                Text(
                  'Please try again later.',
                  textAlign: TextAlign.center,
                  style: AgentTypography.fontSans(
                      color: AgentTheme.textMuted, fontSize: 12.5, height: 1.4),
                ),
                if (onRetry != null) ...[
                  const SizedBox(height: 20),
                  FilledButton.icon(
                    onPressed: onRetry,
                    style: FilledButton.styleFrom(
                        backgroundColor: AgentTheme.primary,
                        foregroundColor: Colors.white),
                    icon: const Icon(Icons.refresh_rounded, size: 18),
                    label: Text('Retry',
                        style:
                            AgentTypography.fontSans(fontWeight: FontWeight.w600)),
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Backend URL editor dialog (dev only). Shared by the Connections tab tile and
// the hidden developer gesture in the tab bar.
// ---------------------------------------------------------------------------
Future<void> showBackendUrlDialog({
  required BuildContext context,
  required String currentUrl,
  required Future<void> Function(String url) onSave,
}) async {
  final ctl = TextEditingController(text: currentUrl);
  String? err;
  final newUrl = await showDialog<String>(
    context: context,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, setLocal) => AlertDialog(
        backgroundColor: AgentTheme.surface,
        title: Text('Backend server',
            style: AgentTypography.fontSans(
                color: AgentTheme.textPrimary,
                fontSize: 15,
                fontWeight: FontWeight.w700)),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TextField(
              controller: ctl,
              autofocus: true,
              keyboardType: TextInputType.url,
              style: AgentTypography.fontMono(
                  color: AgentTheme.textPrimary, fontSize: 13),
              decoration: const InputDecoration(
                hintText: 'https://your-app.example.com',
              ),
            ),
            if (err != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(err!,
                    style: AgentTypography.fontSans(
                        color: AgentTheme.error, fontSize: 12)),
              ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: Text('Cancel',
                style: AgentTypography.fontSans(color: AgentTheme.textMuted)),
          ),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: AgentTheme.primary),
            onPressed: () {
              final text = ctl.text.trim();
              final uri = Uri.tryParse(text);
              if (text.isEmpty ||
                  uri == null ||
                  (uri.scheme != 'http' && uri.scheme != 'https') ||
                  uri.host.isEmpty) {
                setLocal(() => err = 'Enter a full http:// or https:// URL');
                return;
              }
              Navigator.of(ctx).pop(text);
            },
            child: Text('Save & reconnect',
                style: AgentTypography.fontSans(
                    color: Colors.white, fontWeight: FontWeight.w600)),
          ),
        ],
      ),
    ),
  );
  ctl.dispose();
  if (newUrl != null && newUrl != currentUrl) {
    // RootGate persists the URL and re-runs bootstrap (re-auth on the new
    // server), which rebuilds the tree above.
    await onSave(newUrl);
  }
}

// ---------------------------------------------------------------------------
// Tabbed shell: Chat · Code · History · Acc & connections.
// ---------------------------------------------------------------------------
class MainShell extends StatefulWidget {
  final AgentApi api;

  /// Persist a new backend URL and re-run the connect flow (owned by RootGate).
  final Future<void> Function(String url) onReconfigure;
  const MainShell({super.key, required this.api, required this.onReconfigure});
  @override
  State<MainShell> createState() => _MainShellState();
}

class _MainShellState extends State<MainShell> {
  int _index = 0;

  static const _tabs = ['Chat', 'Code', 'History', 'Acc&\nconnections'];

  // Hidden developer gesture: 7 quick taps on the last tab open the backend-URL
  // editor without a rebuild. Inert in release (see _onTabTap).
  int _accTapCount = 0;
  DateTime? _lastAccTap;

  void _onTabTap(int index) {
    setState(() => _index = index);
    if (kReleaseMode) return; // gesture does nothing for real users
    if (index != _tabs.length - 1) {
      _accTapCount = 0;
      return;
    }
    final now = DateTime.now();
    if (_lastAccTap != null &&
        now.difference(_lastAccTap!) > const Duration(seconds: 1)) {
      _accTapCount = 0; // taps must be in quick succession
    }
    _lastAccTap = now;
    _accTapCount++;
    if (_accTapCount >= 7) {
      _accTapCount = 0;
      showBackendUrlDialog(
        context: context,
        currentUrl: widget.api.baseUrl,
        onSave: widget.onReconfigure,
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      ConversationPage(key: const ValueKey('chat_tab'), api: widget.api),
      SetupPage(key: const ValueKey('code_tab'), api: widget.api),
      HistoryPage(key: const ValueKey('hist_tab'), api: widget.api),
      AccountsPage(
        key: const ValueKey('acc_tab'),
        api: widget.api,
        onReconfigure: widget.onReconfigure,
      ),
    ];
    return Scaffold(
      backgroundColor: AgentTheme.bg,
      body: IndexedStack(index: _index, children: pages),
      bottomNavigationBar: SafeArea(
        top: false,
        child: Container(
          height: 62,
          decoration: const BoxDecoration(
            color: AgentTheme.surface,
            border: Border(top: BorderSide(color: AgentTheme.surfaceBorder)),
          ),
          child: Row(
            children: [
              for (var i = 0; i < _tabs.length; i++)
                Expanded(
                  child: _tabCell(label: _tabs[i], index: i),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _tabCell({required String label, required int index}) {
    final selected = _index == index;
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: () => _onTabTap(index),
      child: Container(
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: selected ? AgentTheme.primaryGlow : Colors.transparent,
          border: Border(
            // Vertical divider between cells (skip the leading edge).
            left: BorderSide(
              color: index == 0 ? Colors.transparent : AgentTheme.surfaceBorder,
            ),
            // Highlight bar on top of the selected cell.
            top: BorderSide(
              color: selected ? AgentTheme.primary : Colors.transparent,
              width: 2,
            ),
          ),
        ),
        child: Text(
          label,
          textAlign: TextAlign.center,
          style: AgentTypography.fontSans(
            fontSize: 12.5,
            height: 1.15,
            fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
            color: selected ? AgentTheme.primaryHover : AgentTheme.textMuted,
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Shared Production Form Controls
// ---------------------------------------------------------------------------
Widget _devField({
  required TextEditingController controller,
  required String label,
  String? hint,
  IconData? prefixIcon,
  bool obscure = false,
  int minLines = 1,
  int maxLines = 1,
}) {
  return Padding(
    padding: const EdgeInsets.symmetric(vertical: 7),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label.toUpperCase(),
          style: AgentTypography.fontSans(
            color: AgentTheme.textMuted,
            fontSize: 11,
            fontWeight: FontWeight.w700,
            letterSpacing: 0.8,
          ),
        ),
        const SizedBox(height: 6),
        TextField(
          controller: controller,
          obscureText: obscure,
          minLines: minLines,
          maxLines: maxLines,
          style: AgentTypography.fontMono(
            color: AgentTheme.textPrimary,
            fontSize: 13.5,
          ),
          cursorColor: AgentTheme.primaryHover,
          decoration: InputDecoration(
            hintText: hint,
            hintStyle: AgentTypography.fontMono(
              color: AgentTheme.textMuted.withValues(alpha: 0.5),
              fontSize: 13,
            ),
            prefixIcon: prefixIcon != null
                ? Icon(prefixIcon, size: 17, color: AgentTheme.textMuted)
                : null,
            filled: true,
            fillColor: AgentTheme.surfaceElevated,
            floatingLabelBehavior: FloatingLabelBehavior.never,
            contentPadding:
                const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(12),
              borderSide: const BorderSide(color: AgentTheme.surfaceBorder),
            ),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(12),
              borderSide: const BorderSide(color: AgentTheme.surfaceBorder),
            ),
            focusedBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(12),
              borderSide:
                  const BorderSide(color: AgentTheme.primaryHover, width: 1.5),
            ),
          ),
        ),
      ],
    ),
  );
}

Widget _devButton({
  required VoidCallback? onPressed,
  required String text,
  IconData? icon,
  bool busy = false,
}) {
  return Container(
    height: 50,
    decoration: BoxDecoration(
      borderRadius: BorderRadius.circular(12),
      boxShadow: busy || onPressed == null
          ? []
          : [
              BoxShadow(
                color: AgentTheme.primary.withValues(alpha: 0.35),
                blurRadius: 18,
                spreadRadius: 0,
                offset: const Offset(0, 4),
              )
            ],
    ),
    child: FilledButton(
      onPressed: busy ? null : onPressed,
      style: FilledButton.styleFrom(
        backgroundColor: AgentTheme.primary,
        foregroundColor: Colors.white,
        disabledBackgroundColor: AgentTheme.primary.withValues(alpha: 0.35),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        elevation: 0,
      ),
      child: busy
          ? const SizedBox(
              width: 22,
              height: 22,
              child: CircularProgressIndicator(
                strokeWidth: 2.2,
                valueColor: AlwaysStoppedAnimation<Color>(Colors.white),
              ),
            )
          : Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                if (icon != null) ...[
                  Icon(icon, size: 18),
                  const SizedBox(width: 8),
                ],
                Text(
                  text,
                  style: AgentTypography.fontSans(
                    fontSize: 14.5,
                    fontWeight: FontWeight.w600,
                    letterSpacing: 0.3,
                  ),
                ),
              ],
            ),
    ),
  );
}

// ---------------------------------------------------------------------------
// Provider & Model Selection Helpers
// ---------------------------------------------------------------------------
IconData iconForProvider(String? providerId) {
  final p = (providerId ?? '').toLowerCase();
  if (p.contains('gemini') || p.contains('google')) return Icons.hexagon_rounded;
  if (p.contains('anthropic') || p.contains('claude')) return Icons.psychology_rounded;
  if (p.contains('openai') || p.contains('gpt')) return Icons.auto_awesome_rounded;
  if (p.contains('groq')) return Icons.bolt_rounded;
  if (p.contains('openrouter')) return Icons.alt_route_rounded;
  if (p.contains('ollama')) return Icons.terminal_rounded;
  if (p.contains('mistral')) return Icons.air_rounded;
  if (p.contains('deepseek')) return Icons.explore_rounded;
  if (p.contains('custom') || p.contains('compatible')) return Icons.tune_rounded;
  return Icons.bolt_rounded;
}

Future<Map<String, String>?> showModelPickerSheet({
  required BuildContext context,
  required List<ProviderConnectionInfo> providers,
  required String? currentProvider,
  required String? currentModel,
  VoidCallback? onConnectNew,
}) async {
  return showModalBottomSheet<Map<String, String>>(
    context: context,
    backgroundColor: AgentTheme.surface,
    isScrollControlled: true,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
    ),
    builder: (ctx) {
      return SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(
            maxHeight: MediaQuery.of(ctx).size.height * 0.7,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 18, 20, 10),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Text('Choose model',
                        style: AgentTypography.fontSans(
                            color: AgentTheme.textPrimary,
                            fontSize: 16,
                            fontWeight: FontWeight.w700)),
                    if (onConnectNew != null)
                      GestureDetector(
                        onTap: () {
                          Navigator.of(ctx).pop();
                          onConnectNew();
                        },
                        child: Text(
                          '+ Connect provider',
                          style: AgentTypography.fontSans(
                            color: AgentTheme.primaryHover,
                            fontSize: 12.5,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                  ],
                ),
              ),
              const Divider(color: AgentTheme.surfaceBorder, height: 1),
              if (providers.isEmpty)
                Padding(
                  padding: const EdgeInsets.all(28),
                  child: Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.bolt_rounded,
                            size: 36, color: AgentTheme.textMuted),
                        const SizedBox(height: 12),
                        Text(
                          'No model providers connected',
                          style: AgentTypography.fontSans(
                              color: AgentTheme.textPrimary,
                              fontSize: 14,
                              fontWeight: FontWeight.w600),
                        ),
                        const SizedBox(height: 6),
                        Text(
                          'Connect an AI model API key to start chatting.',
                          textAlign: TextAlign.center,
                          style: AgentTypography.fontSans(
                              color: AgentTheme.textMuted, fontSize: 12),
                        ),
                        if (onConnectNew != null) ...[
                          const SizedBox(height: 16),
                          FilledButton.icon(
                            onPressed: () {
                              Navigator.of(ctx).pop();
                              onConnectNew();
                            },
                            style: FilledButton.styleFrom(
                              backgroundColor: AgentTheme.primary,
                              foregroundColor: Colors.white,
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 18, vertical: 11),
                              shape: RoundedRectangleBorder(
                                  borderRadius: BorderRadius.circular(12)),
                            ),
                            icon: const Icon(Icons.add_rounded, size: 18),
                            label: Text('Connect Model Provider',
                                style: AgentTypography.fontSans(
                                    fontWeight: FontWeight.w600, fontSize: 13)),
                          ),
                        ],
                      ],
                    ),
                  ),
                )
              else
                Flexible(
                  child: ListView(
                    shrinkWrap: true,
                    padding: const EdgeInsets.symmetric(vertical: 8),
                    children: [
                      for (final p in providers) ...[
                        Padding(
                          padding: const EdgeInsets.fromLTRB(20, 10, 20, 4),
                          child: Row(
                            children: [
                              Icon(iconForProvider(p.providerId),
                                  size: 15, color: AgentTheme.primaryHover),
                              const SizedBox(width: 8),
                              Text(
                                p.name,
                                style: AgentTypography.fontSans(
                                  color: AgentTheme.textSecondary,
                                  fontSize: 12,
                                  fontWeight: FontWeight.w700,
                                  letterSpacing: 0.5,
                                ),
                              ),
                              if (p.hint.isNotEmpty) ...[
                                const SizedBox(width: 6),
                                Text(
                                  '• ${p.hint}',
                                  style: AgentTypography.fontSans(
                                    color: AgentTheme.textMuted,
                                    fontSize: 11,
                                  ),
                                ),
                              ],
                            ],
                          ),
                        ),
                        for (final m in (p.models.isNotEmpty ? p.models : [p.providerId]))
                          ListTile(
                            dense: true,
                            leading: Icon(
                              Icons.bolt_rounded,
                              size: 18,
                              color: currentProvider == p.providerId && currentModel == m
                                  ? AgentTheme.primaryHover
                                  : AgentTheme.textMuted,
                            ),
                            title: Text(
                              m,
                              style: AgentTypography.fontSans(
                                color: currentProvider == p.providerId && currentModel == m
                                    ? AgentTheme.textPrimary
                                    : AgentTheme.textSecondary,
                                fontSize: 13.5,
                                fontWeight: currentProvider == p.providerId && currentModel == m
                                    ? FontWeight.w600
                                    : FontWeight.w400,
                              ),
                            ),
                            subtitle: Text(
                              p.name,
                              style: AgentTypography.fontSans(
                                  color: AgentTheme.textMuted, fontSize: 11),
                            ),
                            trailing: currentProvider == p.providerId && currentModel == m
                                ? const Icon(Icons.check_circle_rounded,
                                    size: 18, color: AgentTheme.success)
                                : null,
                            onTap: () {
                              Navigator.of(ctx).pop({'provider': p.providerId, 'model': m});
                            },
                          ),
                        const SizedBox(height: 6),
                      ],
                    ],
                  ),
                ),
            ],
          ),
        ),
      );
    },
  );
}

// ---------------------------------------------------------------------------
// 2. Setup Page (Repository Target & Connected BYOK Execution)
// ---------------------------------------------------------------------------
class SetupPage extends StatefulWidget {
  final AgentApi api;
  const SetupPage({super.key, required this.api});
  @override
  State<SetupPage> createState() => _SetupPageState();
}

class _SetupPageState extends State<SetupPage> {
  final _repo = TextEditingController(text: 'demo/repo');
  final _branch = TextEditingController(text: 'main');
  List<ProviderConnectionInfo> _connectedProviders = [];
  List<CredentialInfo> _credentials = [];
  String? _selectedProvider;
  String? _selectedModel;
  bool _loading = true;
  String? _busy;
  String? _error;

  @override
  void initState() {
    super.initState();
    _loadData();
  }

  @override
  void dispose() {
    _repo.dispose();
    _branch.dispose();
    super.dispose();
  }

  Future<void> _loadData() async {
    try {
      final providers = await widget.api.listConnectedProviders();
      final creds = await widget.api.listCredentials();
      if (!mounted) return;
      setState(() {
        _connectedProviders = providers;
        _credentials = creds;
        _loading = false;
        if (providers.isNotEmpty) {
          if (_selectedProvider == null ||
              !_connectedProviders.any((p) => p.providerId == _selectedProvider)) {
            _selectedProvider = providers.first.providerId;
            _selectedModel = providers.first.models.isNotEmpty
                ? providers.first.models.first
                : 'gpt-4o-mini';
          }
        }
      });
    } catch (e) {
      if (mounted) setState(() => _loading = false);
    }
  }

  bool get _hasGithub =>
      _credentials.any((c) => c.kind == 'git_host' && c.providerName == 'github');

  CredentialInfo? get _githubCred => _credentials
      .where((c) => c.kind == 'git_host' && c.providerName == 'github')
      .firstOrNull;

  ProviderConnectionInfo? get _currentProviderInfo => _connectedProviders
      .where((p) => p.providerId == _selectedProvider)
      .firstOrNull;

  Future<void> _connectGithub() async {
    final ctl = TextEditingController();
    final ok = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AgentTheme.surface,
        shape: const RoundedRectangleBorder(
            borderRadius: BorderRadius.all(Radius.circular(16)),
            side: BorderSide(color: AgentTheme.surfaceBorder)),
        title: Text('Connect GitHub',
            style: AgentTypography.fontSans(
                color: AgentTheme.textPrimary, fontWeight: FontWeight.w600)),
        content: TextField(
          controller: ctl,
          obscureText: true,
          autofocus: true,
          style: AgentTypography.fontMono(color: AgentTheme.textPrimary, fontSize: 13.5),
          decoration: InputDecoration(
            hintText: 'Paste Personal Access Token (ghp_...)',
            hintStyle: AgentTypography.fontMono(color: AgentTheme.textMuted, fontSize: 12),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(10),
              borderSide: const BorderSide(color: AgentTheme.surfaceBorder),
            ),
            focusedBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(10),
              borderSide: const BorderSide(color: AgentTheme.primaryHover, width: 1.5),
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: Text('Cancel', style: AgentTypography.fontSans(color: AgentTheme.textMuted)),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(ctl.text.trim()),
            child: Text('Connect',
                style: AgentTypography.fontSans(
                    color: AgentTheme.primaryHover, fontWeight: FontWeight.w600)),
          ),
        ],
      ),
    );
    if (ok != null && ok.isNotEmpty) {
      try {
        await widget.api.addCredential(
            kind: 'git_host', providerName: 'github', secret: ok, label: 'default');
        await _loadData();
      } catch (e) {
        if (mounted) setState(() => _error = 'Could not save GitHub token: $e');
      }
    }
  }

  Future<void> _pickModel() async {
    final sel = await showModelPickerSheet(
      context: context,
      providers: _connectedProviders,
      currentProvider: _selectedProvider,
      currentModel: _selectedModel,
    );
    if (sel != null && mounted) {
      setState(() {
        _selectedProvider = sel['provider'];
        _selectedModel = sel['model'];
      });
    }
  }

  Future<void> _create() async {
    if (!_hasGithub) {
      setState(() => _error = 'Please connect your GitHub account first.');
      return;
    }
    if (_selectedProvider == null || _selectedModel == null) {
      setState(() => _error = 'Please select or connect an AI model provider.');
      return;
    }
    final repo = _repo.text.trim();
    if (!RegExp(r'^[^/\s]+/[^/\s]+$').hasMatch(repo)) {
      setState(() =>
          _error = 'Repository must be in owner/repo form, e.g. octocat/Hello-World.');
      return;
    }

    setState(() {
      _busy = 'Provisioning sandbox & cloning repo…';
      _error = null;
    });

    try {
      final sid = await widget.api.createSession(
        repoFullName: repo,
        branch: _branch.text.trim(),
        modelProvider: _selectedProvider!,
        modelName: _selectedModel!,
      );
      if (!mounted) return;
      Navigator.of(context).push(MaterialPageRoute(
          builder: (_) => ChatPage(api: widget.api, sessionId: sid)));
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    final provInfo = _currentProviderInfo;
    final provName = provInfo?.name ?? (_selectedProvider ?? 'No provider');
    final gitCred = _githubCred;

    return Scaffold(
      backgroundColor: AgentTheme.bg,
      appBar: AppBar(
        title: Text(
          'Code',
          style: AgentTypography.fontSans(fontWeight: FontWeight.w600, fontSize: 15),
        ),
        actions: [
          IconButton(
            tooltip: 'Refresh connections',
            icon: const Icon(Icons.refresh_rounded, size: 20, color: AgentTheme.textMuted),
            onPressed: _loadData,
          ),
        ],
      ),
      body: SafeArea(
        child: _loading
            ? const Center(
                child: CircularProgressIndicator(
                  valueColor: AlwaysStoppedAnimation<Color>(AgentTheme.primaryHover),
                ),
              )
            : SingleChildScrollView(
                padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
                child: Center(
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 440),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        // Card 1: AI Model Selection
                        Container(
                          margin: const EdgeInsets.only(bottom: 14),
                          padding: const EdgeInsets.all(16),
                          decoration: BoxDecoration(
                            color: AgentTheme.surface,
                            borderRadius: BorderRadius.circular(16),
                            border: Border.all(color: AgentTheme.surfaceBorder),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'AI MODEL (CONNECTED)',
                                style: AgentTypography.fontSans(
                                  color: AgentTheme.textMuted,
                                  fontSize: 11,
                                  fontWeight: FontWeight.w700,
                                  letterSpacing: 0.8,
                                ),
                              ),
                              const SizedBox(height: 10),
                              if (_connectedProviders.isEmpty)
                                InkWell(
                                  borderRadius: BorderRadius.circular(12),
                                  onTap: () {
                                    ScaffoldMessenger.of(context).showSnackBar(
                                      const SnackBar(
                                        content: Text(
                                          'Go to "Acc& connections" tab to connect an AI provider.',
                                        ),
                                      ),
                                    );
                                  },
                                  child: Container(
                                    padding: const EdgeInsets.symmetric(
                                        horizontal: 14, vertical: 12),
                                    decoration: BoxDecoration(
                                      color: AgentTheme.surfaceElevated,
                                      borderRadius: BorderRadius.circular(12),
                                      border: Border.all(
                                          color: AgentTheme.actionAmber.withValues(alpha: 0.4)),
                                    ),
                                    child: Row(
                                      children: [
                                        const Icon(Icons.warning_amber_rounded,
                                            size: 20, color: AgentTheme.actionAmber),
                                        const SizedBox(width: 10),
                                        Expanded(
                                          child: Text(
                                            'No AI Provider Connected',
                                            style: AgentTypography.fontSans(
                                              color: AgentTheme.actionAmber,
                                              fontSize: 13,
                                              fontWeight: FontWeight.w600,
                                            ),
                                          ),
                                        ),
                                        Text(
                                          'Connect in Acc& tab →',
                                          style: AgentTypography.fontSans(
                                              color: AgentTheme.textMuted, fontSize: 11.5),
                                        ),
                                      ],
                                    ),
                                  ),
                                )
                              else
                                InkWell(
                                  borderRadius: BorderRadius.circular(12),
                                  onTap: _pickModel,
                                  child: Container(
                                    padding: const EdgeInsets.symmetric(
                                        horizontal: 14, vertical: 12),
                                    decoration: BoxDecoration(
                                      color: AgentTheme.surfaceElevated,
                                      borderRadius: BorderRadius.circular(12),
                                      border: Border.all(color: AgentTheme.surfaceBorder),
                                    ),
                                    child: Row(
                                      children: [
                                        Icon(
                                          iconForProvider(_selectedProvider),
                                          size: 20,
                                          color: AgentTheme.primaryHover,
                                        ),
                                        const SizedBox(width: 12),
                                        Expanded(
                                          child: Column(
                                            crossAxisAlignment: CrossAxisAlignment.start,
                                            children: [
                                              Text(
                                                provName,
                                                style: AgentTypography.fontSans(
                                                  color: AgentTheme.textPrimary,
                                                  fontSize: 13.5,
                                                  fontWeight: FontWeight.w600,
                                                ),
                                              ),
                                              const SizedBox(height: 2),
                                              Text(
                                                _selectedModel ?? 'Choose a model',
                                                style: AgentTypography.fontMono(
                                                  color: AgentTheme.primaryHover,
                                                  fontSize: 12,
                                                  fontWeight: FontWeight.w500,
                                                ),
                                              ),
                                            ],
                                          ),
                                        ),
                                        Container(
                                          padding: const EdgeInsets.symmetric(
                                              horizontal: 8, vertical: 4),
                                          decoration: BoxDecoration(
                                            color: AgentTheme.primary.withValues(alpha: 0.15),
                                            borderRadius: BorderRadius.circular(8),
                                          ),
                                          child: Row(
                                            mainAxisSize: MainAxisSize.min,
                                            children: [
                                              Text(
                                                'Change',
                                                style: AgentTypography.fontSans(
                                                  color: AgentTheme.primaryHover,
                                                  fontSize: 11.5,
                                                  fontWeight: FontWeight.w600,
                                                ),
                                              ),
                                              const SizedBox(width: 2),
                                              const Icon(Icons.arrow_drop_down_rounded,
                                                  size: 16, color: AgentTheme.primaryHover),
                                            ],
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                ),
                            ],
                          ),
                        ),

                        // Card 2: GitHub Account Status
                        Container(
                          margin: const EdgeInsets.only(bottom: 14),
                          padding: const EdgeInsets.all(16),
                          decoration: BoxDecoration(
                            color: AgentTheme.surface,
                            borderRadius: BorderRadius.circular(16),
                            border: Border.all(color: AgentTheme.surfaceBorder),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'GITHUB ACCOUNT (BYOK)',
                                style: AgentTypography.fontSans(
                                  color: AgentTheme.textMuted,
                                  fontSize: 11,
                                  fontWeight: FontWeight.w700,
                                  letterSpacing: 0.8,
                                ),
                              ),
                              const SizedBox(height: 10),
                              if (!_hasGithub)
                                InkWell(
                                  borderRadius: BorderRadius.circular(12),
                                  onTap: _connectGithub,
                                  child: Container(
                                    padding: const EdgeInsets.symmetric(
                                        horizontal: 14, vertical: 12),
                                    decoration: BoxDecoration(
                                      color: AgentTheme.surfaceElevated,
                                      borderRadius: BorderRadius.circular(12),
                                      border: Border.all(
                                          color: AgentTheme.actionAmber.withValues(alpha: 0.4)),
                                    ),
                                    child: Row(
                                      children: [
                                        const Icon(Icons.warning_amber_rounded,
                                            size: 20, color: AgentTheme.actionAmber),
                                        const SizedBox(width: 10),
                                        Expanded(
                                          child: Text(
                                            'GitHub PAT Required',
                                            style: AgentTypography.fontSans(
                                              color: AgentTheme.actionAmber,
                                              fontSize: 13,
                                              fontWeight: FontWeight.w600,
                                            ),
                                          ),
                                        ),
                                        Text(
                                          '+ Connect PAT',
                                          style: AgentTypography.fontSans(
                                              color: AgentTheme.primaryHover,
                                              fontSize: 12,
                                              fontWeight: FontWeight.w700),
                                        ),
                                      ],
                                    ),
                                  ),
                                )
                              else
                                Container(
                                  padding: const EdgeInsets.symmetric(
                                      horizontal: 14, vertical: 12),
                                  decoration: BoxDecoration(
                                    color: AgentTheme.surfaceElevated,
                                    borderRadius: BorderRadius.circular(12),
                                    border: Border.all(color: AgentTheme.surfaceBorder),
                                  ),
                                  child: Row(
                                    children: [
                                      const Icon(Icons.code_rounded,
                                          size: 20, color: AgentTheme.textPrimary),
                                      const SizedBox(width: 12),
                                      Expanded(
                                        child: Column(
                                          crossAxisAlignment: CrossAxisAlignment.start,
                                          children: [
                                            Row(
                                              children: [
                                                Text(
                                                  'GitHub',
                                                  style: AgentTypography.fontSans(
                                                    color: AgentTheme.textPrimary,
                                                    fontSize: 13.5,
                                                    fontWeight: FontWeight.w600,
                                                  ),
                                                ),
                                                const SizedBox(width: 8),
                                                Container(
                                                  width: 6,
                                                  height: 6,
                                                  decoration: const BoxDecoration(
                                                    color: AgentTheme.success,
                                                    shape: BoxShape.circle,
                                                  ),
                                                ),
                                                const SizedBox(width: 5),
                                                Text(
                                                  'Connected',
                                                  style: AgentTypography.fontSans(
                                                    color: AgentTheme.success,
                                                    fontSize: 11,
                                                    fontWeight: FontWeight.w600,
                                                  ),
                                                ),
                                              ],
                                            ),
                                            const SizedBox(height: 2),
                                            Text(
                                              'Personal Access Token · ends in ${gitCred?.hint ?? "saved"}',
                                              style: AgentTypography.fontMono(
                                                color: AgentTheme.textMuted,
                                                fontSize: 11,
                                              ),
                                            ),
                                          ],
                                        ),
                                      ),
                                      IconButton(
                                        tooltip: 'Update Token',
                                        icon: const Icon(Icons.edit_outlined,
                                            size: 17, color: AgentTheme.textMuted),
                                        onPressed: _connectGithub,
                                      ),
                                    ],
                                  ),
                                ),
                            ],
                          ),
                        ),

                        // Card 3: Repository & Branch Target
                        Container(
                          padding: const EdgeInsets.all(18),
                          decoration: BoxDecoration(
                            color: AgentTheme.surface,
                            borderRadius: BorderRadius.circular(16),
                            border: Border.all(color: AgentTheme.surfaceBorder),
                            boxShadow: const [
                              BoxShadow(
                                color: Colors.black26,
                                blurRadius: 16,
                                offset: Offset(0, 4),
                              ),
                            ],
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Row(
                                children: [
                                  Expanded(
                                    flex: 2,
                                    child: _devField(
                                      controller: _repo,
                                      label: 'Repo (owner/repo)',
                                      hint: 'demo/repo',
                                      prefixIcon: Icons.folder_outlined,
                                    ),
                                  ),
                                  const SizedBox(width: 10),
                                  Expanded(
                                    flex: 1,
                                    child: _devField(
                                      controller: _branch,
                                      label: 'Branch',
                                      hint: 'main',
                                      prefixIcon: Icons.account_tree_outlined,
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 14),

                              if (_error != null)
                                Container(
                                  margin: const EdgeInsets.only(bottom: 14),
                                  padding: const EdgeInsets.all(12),
                                  decoration: BoxDecoration(
                                    color: AgentTheme.errorBg,
                                    borderRadius: BorderRadius.circular(10),
                                    border: Border.all(
                                        color: AgentTheme.error.withValues(alpha: 0.4)),
                                  ),
                                  child: Text(
                                    _error!,
                                    style: AgentTypography.fontSans(
                                      color: AgentTheme.error,
                                      fontSize: 12.5,
                                    ),
                                  ),
                                ),

                              if (_busy != null)
                                Padding(
                                  padding: const EdgeInsets.symmetric(vertical: 16),
                                  child: Row(
                                    children: [
                                      const SizedBox(
                                        width: 20,
                                        height: 20,
                                        child: CircularProgressIndicator(
                                          strokeWidth: 2.2,
                                          valueColor: AlwaysStoppedAnimation<Color>(
                                              AgentTheme.primaryHover),
                                        ),
                                      ),
                                      const SizedBox(width: 12),
                                      Expanded(
                                        child: Text(
                                          _busy!,
                                          style: AgentTypography.fontMono(
                                            color: AgentTheme.textSecondary,
                                            fontSize: 12.5,
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                )
                              else
                                _devButton(
                                  onPressed: (_hasGithub && _selectedProvider != null)
                                      ? _create
                                      : null,
                                  text: 'Initialize & Start Sandbox',
                                  icon: Icons.rocket_launch_rounded,
                                ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// 3. Chat Page & Developer Tools Stream Timeline
// ---------------------------------------------------------------------------
class TimelineItem {
  final String kind; // user | assistant | tool | status | error
  String text;
  bool ok;
  TimelineItem(this.kind, this.text, {this.ok = true});
}

class ChatPage extends StatefulWidget {
  final AgentApi api;
  final String sessionId;
  const ChatPage({super.key, required this.api, required this.sessionId});
  @override
  State<ChatPage> createState() => _ChatPageState();
}

class _ChatPageState extends State<ChatPage> with WidgetsBindingObserver {
  final _input =
      TextEditingController(text: 'Add a subtract function to app.py');
  final _scroll = ScrollController();
  final List<TimelineItem> _items = [];
  List<DiffEntry> _diffs = [];
  bool _running = false;

  /// Attachments picked but not yet sent. They are uploaded when the message is
  /// sent, so cancelling a message costs nothing server-side.
  final List<PickedAttachment> _pending = [];

  // Live SSE subscription for the current run; cancelled on dispose so leaving
  // the screen mid-run aborts the stream instead of writing to a dead State.
  StreamSubscription<SseEvent>? _sub;
  Completer<bool>? _streamDone;
  TimelineItem? _assistant; // the assistant bubble currently being streamed into

  // Reconnect state: the backend persists every event with a monotonic seq and
  // replays from Last-Event-ID, so a dropped connection resumes without loss.
  int? _lastEventId; // highest event seq processed so far
  bool _sawDone = false; // terminal 'done' event seen this run
  static const _maxReconnects = 5;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    // Android can destroy MainActivity while the camera is in front; the pick
    // then arrives only via retrieveLostData, on relaunch.
    _recoverLostAttachment();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _recoverLostAttachment();
  }

  Future<void> _recoverLostAttachment() async {
    try {
      final recovered = await AttachmentPicker.instance.recoverLost();
      if (!mounted || recovered.isEmpty) return;
      setState(() => _pending.addAll(recovered));
      _add(TimelineItem('status',
          '📎 recovered ${recovered.length} attachment(s) after the app restarted'));
    } catch (e) {
      if (mounted) _add(TimelineItem('error', '⚠ $e', ok: false));
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _sub?.cancel();
    if (_streamDone != null && !_streamDone!.isCompleted) {
      _streamDone!.complete(_sawDone);
    }
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _add(TimelineItem it) {
    if (!mounted) return;
    setState(() => _items.add(it));
    _scrollDown();
  }

  void _scrollDown() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) {
        final disableAnimations =
            MediaQuery.maybeOf(context)?.disableAnimations ?? false;
        if (disableAnimations) {
          _scroll.jumpTo(_scroll.position.maxScrollExtent);
        } else {
          _scroll.animateTo(
            _scroll.position.maxScrollExtent,
            duration: const Duration(milliseconds: 150),
            curve: Curves.easeOut,
          );
        }
      }
    });
  }

  /// Open the attach sheet, then hold the picks until the message is sent.
  Future<void> _attach() async {
    final source = await showModalBottomSheet<AttachmentSource>(
      context: context,
      backgroundColor: AgentTheme.surface,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(16)),
      ),
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            for (final option in const [
              (AttachmentSource.gallery, Icons.photo_library_rounded, 'Photo library'),
              (AttachmentSource.camera, Icons.photo_camera_rounded, 'Take a photo'),
              (AttachmentSource.file, Icons.attach_file_rounded, 'File'),
            ])
              ListTile(
                leading: Icon(option.$2, color: AgentTheme.primaryHover, size: 20),
                title: Text(
                  option.$3,
                  style: AgentTypography.fontSans(
                    color: AgentTheme.textPrimary,
                    fontSize: 14,
                  ),
                ),
                onTap: () => Navigator.of(ctx).pop(option.$1),
              ),
          ],
        ),
      ),
    );
    if (source == null || !mounted) return;

    try {
      final picked = await AttachmentPicker.instance.pick(source);
      if (!mounted || picked.isEmpty) return;
      final tooBig = picked
          .where((p) => p.sizeBytes > AgentApi.maxAttachmentBytes)
          .map((p) => p.filename)
          .toList();
      setState(() {
        _pending.addAll(
          picked.where((p) => p.sizeBytes <= AgentApi.maxAttachmentBytes),
        );
      });
      if (tooBig.isNotEmpty) {
        _add(TimelineItem(
            'error', '⚠ too large to attach (25MB limit): ${tooBig.join(', ')}',
            ok: false));
      }
    } catch (e) {
      if (mounted) _add(TimelineItem('error', '⚠ $e', ok: false));
    }
  }

  Future<void> _send() async {
    final text = _input.text.trim();
    if (text.isEmpty || _running) return;
    _input.clear();
    final attachments = List<PickedAttachment>.from(_pending);
    setState(() {
      _running = true;
      _diffs = [];
      _pending.clear();
    });
    _add(TimelineItem(
      'user',
      attachments.isEmpty
          ? text
          : '$text\n\n📎 ${attachments.map((a) => a.filename).join(', ')}',
    ));
    _assistant = null;
    _lastEventId = null;
    _sawDone = false;

    try {
      // Upload first: the ids have to exist before the message references them.
      // A failure here must not post the message, or the agent would answer
      // without the file the user attached.
      final ids = <String>[];
      if (attachments.isNotEmpty) {
        _add(TimelineItem('status',
            '⬆ uploading ${attachments.length} attachment(s)…'));
        for (final a in attachments) {
          ids.add(await widget.api.uploadAttachment(
            filename: a.filename,
            bytes: a.bytes,
            mimeType: a.mimeType,
          ));
        }
      }
      await widget.api.postMessage(widget.sessionId, text, attachmentIds: ids);
      await _runStream();
      if (!mounted) return;
      await _loadDiffs();
    } catch (e) {
      _add(TimelineItem('error', '⚠ $e', ok: false));
    } finally {
      if (mounted) setState(() => _running = false);
    }
  }

  /// Stream the run to completion, transparently reconnecting on a dropped
  /// connection. The backend replays missed events from [_lastEventId], so the
  /// only user-visible effect of a drop is a brief "reconnecting" status line.
  Future<void> _runStream() async {
    var attempts = 0;
    while (mounted) {
      final sawDone = await _streamOnce();
      if (sawDone || !mounted) return;
      // Stream ended before the terminal 'done' → the connection dropped while
      // the agent is (likely) still running server-side. Reconnect with backoff.
      attempts++;
      if (attempts > _maxReconnects) {
        _add(TimelineItem(
            'error',
            '⚠ connection lost — gave up after $_maxReconnects reconnect attempts. '
                'Pull to retry or resend.',
            ok: false));
        return;
      }
      _add(TimelineItem(
          'status', '↻ connection lost, reconnecting ($attempts/$_maxReconnects)…'));
      final backoffMs = min(400 * (1 << (attempts - 1)), 5000);
      await Future<void>.delayed(Duration(milliseconds: backoffMs));
    }
  }

  /// One connection attempt. Resolves to true if the terminal 'done' arrived,
  /// false if the stream ended first (a drop). The subscription is stored so
  /// [dispose] can abort it.
  Future<bool> _streamOnce() {
    final done = Completer<bool>();
    _streamDone = done;
    void finish() {
      if (!done.isCompleted) done.complete(_sawDone);
    }

    _sub = widget.api
        .streamEvents(widget.sessionId, lastEventId: _lastEventId)
        .listen(
      _handleEvent,
      // A pipeline error is a drop, not a backend error; let _runStream reconnect.
      onError: (Object _) => finish(),
      onDone: finish,
      cancelOnError: true,
    );
    return done.future;
  }

  void _handleEvent(SseEvent ev) {
    if (!mounted) return;
    // Dedup across reconnects (the server replays by seq; guard belt-and-braces).
    if (ev.id != null) {
      if (_lastEventId != null && ev.id! <= _lastEventId!) return;
      _lastEventId = ev.id;
    }
    switch (ev.event) {
      case 'message.start':
        _add(TimelineItem('status', '● agent session loop started'));
      case 'token':
        final chunk = ev.data['text'] as String? ?? '';
        if (_assistant == null) {
          _assistant = TimelineItem('assistant', chunk);
          _add(_assistant!);
        } else {
          setState(() => _assistant!.text += chunk);
          _scrollDown();
        }
      case 'tool.start':
        final name = ev.data['name'];
        final args = ev.data['arguments'];
        _add(TimelineItem('tool', '🔧 $name  $args'));
      case 'tool.end':
        final ok = ev.data['ok'] == true;
        _add(TimelineItem(
            'tool',
            '${ok ? '✓' : '✗'} ${ev.data['name']} → ${ev.data['display']}',
            ok: ok));
      case 'message.complete':
        // Fallback for providers/models that don't stream token-by-token: if no
        // tokens arrived, show the final content so the reply isn't empty.
        final content = ev.data['content'] as String? ?? '';
        if (content.isNotEmpty &&
            (_assistant == null || _assistant!.text.isEmpty)) {
          if (_assistant == null) {
            _assistant = TimelineItem('assistant', content);
            _add(_assistant!);
          } else {
            setState(() => _assistant!.text = content);
            _scrollDown();
          }
        }
      case 'error':
        // Backend agent errors carry a seq id; a synthetic transport-drop error
        // has none — suppress the latter so the reconnect status covers it.
        if (ev.id != null) {
          _add(TimelineItem('error', '⚠ ${ev.data['message']}', ok: false));
        }
      case 'done':
        _sawDone = true;
    }
  }

  /// Row of picked-but-unsent attachments, each removable before sending.
  Widget _pendingAttachmentChips() {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.only(bottom: 8, left: 4, right: 4),
      child: Wrap(
        spacing: 6,
        runSpacing: 6,
        children: [
          for (final a in _pending)
            Chip(
              key: ValueKey('pending-${a.filename}-${a.sizeBytes}'),
              avatar: Icon(
                a.isImage ? Icons.image_outlined : Icons.description_outlined,
                size: 15,
                color: AgentTheme.primaryHover,
              ),
              label: Text(
                '${a.filename} · ${a.humanSize}',
                style: AgentTypography.fontSans(
                  color: AgentTheme.textSecondary,
                  fontSize: 11.5,
                ),
              ),
              backgroundColor: AgentTheme.bg,
              side: const BorderSide(color: AgentTheme.surfaceBorder),
              deleteIcon: const Icon(Icons.close_rounded, size: 14),
              deleteIconColor: AgentTheme.textMuted,
              onDeleted: _running
                  ? null
                  : () => setState(() => _pending.remove(a)),
              materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
              visualDensity: VisualDensity.compact,
            ),
        ],
      ),
    );
  }

  Future<void> _loadDiffs() async {
    final diffs = await widget.api.pendingDiffs(widget.sessionId);
    if (!mounted) return;
    setState(() => _diffs = diffs);
    _scrollDown();
  }

  Future<void> _approve() async {
    try {
      final res = await widget.api
          .approve(widget.sessionId, 'Approved via mobile client');
      // Read defensively: a successful approve must not be reported as a failure
      // just because an optional field is missing or shorter than expected.
      final sha = res['commit_sha']?.toString() ?? '';
      final shortSha = sha.length >= 7 ? sha.substring(0, 7) : sha;
      final files = (res['files'] as List?)?.join(', ') ?? '';
      _add(TimelineItem(
          'status',
          '✓ committed ${shortSha.isEmpty ? '(no sha)' : shortSha} · '
              'pushed=${res['pushed'] ?? false}${files.isEmpty ? '' : ' · $files'}'));
      if (!mounted) return;
      setState(() => _diffs = []);
    } catch (e) {
      _add(TimelineItem('error', '⚠ approve failed: $e', ok: false));
    }
  }

  void _reject() {
    _add(TimelineItem(
        'status', '✗ diff rejected (left uncommitted in the sandbox)'));
    setState(() => _diffs = []);
  }

  @override
  Widget build(BuildContext context) {
    final sessionPrefix = widget.sessionId.length >= 8
        ? widget.sessionId.substring(0, 8)
        : widget.sessionId;

    return Scaffold(
      backgroundColor: AgentTheme.bg,
      appBar: AppBar(
        title: Row(
          children: [
            const Icon(Icons.terminal_rounded,
                size: 18, color: AgentTheme.primaryHover),
            const SizedBox(width: 8),
            Text(
              'Agent Sandbox',
              style: AgentTypography.fontSans(
                  fontWeight: FontWeight.w600, fontSize: 15),
            ),
          ],
        ),
        actions: [
          Container(
            margin: const EdgeInsets.only(right: 14),
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
            decoration: BoxDecoration(
              color: AgentTheme.surface,
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: AgentTheme.surfaceBorder),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Container(
                  width: 6,
                  height: 6,
                  decoration: const BoxDecoration(
                    color: AgentTheme.success,
                    shape: BoxShape.circle,
                  ),
                ),
                const SizedBox(width: 6),
                Text(
                  sessionPrefix,
                  style: AgentTypography.fontMono(
                    fontSize: 11,
                    color: AgentTheme.textMuted,
                  ),
                ),
              ],
            ),
          ),
        ],
        bottom: PreferredSize(
          preferredSize: const Size.fromHeight(20),
          child: Container(
            padding: const EdgeInsets.only(bottom: 4, left: 16, right: 16),
            alignment: Alignment.centerLeft,
            child: Text(
              'git: main  |  sandbox: active',
              style: AgentTypography.fontMono(
                fontSize: 11,
                color: AgentTheme.textMuted.withValues(alpha: 0.7),
              ),
            ),
          ),
        ),
      ),
      body: Column(
        children: [
          Expanded(
            child: ListView.builder(
              controller: _scroll,
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              itemCount: _items.length + (_diffs.isNotEmpty ? 1 : 0),
              itemBuilder: (context, i) {
                if (i >= _items.length) return _diffCard();
                return _renderItem(_items[i]);
              },
            ),
          ),
          if (_running)
            const LinearProgressIndicator(
              color: AgentTheme.primary,
              backgroundColor: AgentTheme.surface,
              minHeight: 2,
            ),
          SafeArea(
            top: false,
            child: Container(
              padding: const EdgeInsets.all(8),
              decoration: const BoxDecoration(
                color: AgentTheme.surface,
                border: Border(
                  top: BorderSide(color: AgentTheme.surfaceBorder),
                ),
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (_pending.isNotEmpty) _pendingAttachmentChips(),
                  Row(
                children: [
                  IconButton(
                    onPressed: _running ? null : _attach,
                    tooltip: 'Attach an image or file',
                    icon: const Icon(Icons.add_photo_alternate_outlined,
                        size: 21, color: AgentTheme.textMuted),
                  ),
                  Expanded(
                    child: TextField(
                      controller: _input,
                      minLines: 1,
                      maxLines: 4,
                      style: AgentTypography.fontSans(
                        color: AgentTheme.textPrimary,
                        fontSize: 14,
                      ),
                      decoration: InputDecoration(
                        hintText: 'Ask the agent to code or edit…',
                        hintStyle: AgentTypography.fontSans(
                          color: AgentTheme.textMuted.withValues(alpha: 0.6),
                          fontSize: 13.5,
                        ),
                        filled: true,
                        fillColor: AgentTheme.bg,
                        contentPadding: const EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 10,
                        ),
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(10),
                          borderSide:
                              const BorderSide(color: AgentTheme.surfaceBorder),
                        ),
                        enabledBorder: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(10),
                          borderSide:
                              const BorderSide(color: AgentTheme.surfaceBorder),
                        ),
                        focusedBorder: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(10),
                          borderSide: const BorderSide(
                            color: AgentTheme.primary,
                            width: 1.5,
                          ),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  IconButton.filled(
                    onPressed: _running ? null : _send,
                    style: IconButton.styleFrom(
                      backgroundColor: AgentTheme.primary,
                      foregroundColor: Colors.white,
                      disabledBackgroundColor:
                          AgentTheme.primary.withValues(alpha: 0.4),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(10),
                      ),
                    ),
                    icon: const Icon(Icons.send, size: 18),
                  ),
                ],
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _renderItem(TimelineItem it) {
    switch (it.kind) {
      case 'tool':
        return _toolReceiptCard(it);
      case 'user':
        return _userBubble(it);
      case 'assistant':
        return _assistantBubble(it);
      case 'status':
        return _statusItem(it);
      case 'error':
        return _errorCard(it);
      default:
        return _statusItem(it);
    }
  }

  /// Tool execution receipt card:
  /// Developer log styling with JetBrains Mono font + Amber action accent border + receipt surface.
  Widget _toolReceiptCard(TimelineItem it) {
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 4),
        constraints: BoxConstraints(
          maxWidth: MediaQuery.of(context).size.width * 0.92,
        ),
        decoration: BoxDecoration(
          color: AgentTheme.receiptSurface,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: AgentTheme.surfaceBorder),
        ),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(10),
          child: IntrinsicHeight(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                // Amber side indicator line
                Container(
                  width: 3.5,
                  color: AgentTheme.actionAmber,
                ),
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.all(10),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Row(
                          children: [
                            const Icon(
                              Icons.code_rounded,
                              size: 13,
                              color: AgentTheme.actionAmber,
                            ),
                            const SizedBox(width: 6),
                            Text(
                              'TOOL EXECUTION',
                              style: AgentTypography.fontMono(
                                color: AgentTheme.actionAmber,
                                fontSize: 10,
                                fontWeight: FontWeight.bold,
                                letterSpacing: 0.8,
                              ),
                            ),
                            const Spacer(),
                            Container(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 5, vertical: 1.5),
                              decoration: BoxDecoration(
                                color: it.ok
                                    ? AgentTheme.success.withValues(alpha: 0.15)
                                    : AgentTheme.error.withValues(alpha: 0.15),
                                borderRadius: BorderRadius.circular(4),
                              ),
                              child: Text(
                                it.ok ? 'SUCCESS' : 'FAILED',
                                style: AgentTypography.fontMono(
                                  color: it.ok
                                      ? AgentTheme.success
                                      : AgentTheme.error,
                                  fontSize: 9.5,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 6),
                        Text(
                          it.text,
                          style: AgentTypography.fontMono(
                            color: AgentTheme.textPrimary,
                            fontSize: 12,
                            height: 1.35,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _userBubble(TimelineItem it) {
    return Align(
      alignment: Alignment.centerRight,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 9),
        constraints: BoxConstraints(
          maxWidth: MediaQuery.of(context).size.width * 0.80,
        ),
        decoration: BoxDecoration(
          color: AgentTheme.primary,
          borderRadius: const BorderRadius.only(
            topLeft: Radius.circular(14),
            topRight: Radius.circular(14),
            bottomLeft: Radius.circular(14),
            bottomRight: Radius.circular(3),
          ),
        ),
        child: Text(
          it.text,
          style: AgentTypography.fontSans(
            color: Colors.white,
            fontSize: 14,
            height: 1.3,
            fontWeight: FontWeight.w400,
          ),
        ),
      ),
    );
  }

  Widget _assistantBubble(TimelineItem it) {
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 9),
        constraints: BoxConstraints(
          maxWidth: MediaQuery.of(context).size.width * 0.85,
        ),
        decoration: BoxDecoration(
          color: AgentTheme.surface,
          borderRadius: const BorderRadius.only(
            topLeft: Radius.circular(14),
            topRight: Radius.circular(14),
            bottomLeft: Radius.circular(3),
            bottomRight: Radius.circular(14),
          ),
          border: Border.all(color: AgentTheme.surfaceBorder),
        ),
        child: GptMarkdown(
          it.text,
          style: AgentTypography.fontSans(
            color: AgentTheme.textPrimary,
            fontSize: 14,
            height: 1.35,
          ),
        ),
      ),
    );
  }

  Widget _statusItem(TimelineItem it) {
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 3),
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(
          color: AgentTheme.surface,
          borderRadius: BorderRadius.circular(6),
          border: Border.all(color: AgentTheme.surfaceBorder),
        ),
        child: Text(
          it.text,
          style: AgentTypography.fontMono(
            color: AgentTheme.actionAmber,
            fontSize: 11,
          ),
        ),
      ),
    );
  }

  Widget _errorCard(TimelineItem it) {
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          color: AgentTheme.errorBg,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: AgentTheme.error.withValues(alpha: 0.4)),
        ),
        child: Text(
          it.text,
          style: AgentTypography.fontSans(
            color: AgentTheme.error,
            fontSize: 13,
          ),
        ),
      ),
    );
  }

  Widget _diffCard() {
    return Container(
      margin: const EdgeInsets.symmetric(vertical: 6),
      decoration: BoxDecoration(
        color: AgentTheme.surface,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: AgentTheme.actionAmber.withValues(alpha: 0.6)),
      ),
      padding: const EdgeInsets.all(12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              const Icon(Icons.difference_outlined,
                  size: 15, color: AgentTheme.actionAmber),
              const SizedBox(width: 6),
              Text(
                'Proposed changes',
                style: AgentTypography.fontMono(
                  color: AgentTheme.actionAmber,
                  fontWeight: FontWeight.bold,
                  fontSize: 13,
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          for (final d in _diffs) ...[
            Text(
              '📄 ${d.filePath}',
              style: AgentTypography.fontMono(
                color: AgentTheme.textPrimary,
                fontWeight: FontWeight.w600,
                fontSize: 12.5,
              ),
            ),
            Container(
              width: double.infinity,
              margin: const EdgeInsets.only(top: 4, bottom: 8),
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: AgentTheme.codeBg,
                borderRadius: BorderRadius.circular(8),
                border: Border.all(color: AgentTheme.surfaceBorder),
              ),
              child: Text(
                (d.after ?? '').trim(),
                style: AgentTypography.fontMono(
                  color: AgentTheme.textPrimary,
                  fontSize: 11.5,
                  height: 1.35,
                ),
              ),
            ),
          ],
          const SizedBox(height: 4),
          Row(
            children: [
              Expanded(
                child: SizedBox(
                  height: 38,
                  child: FilledButton.icon(
                    onPressed: _approve,
                    style: FilledButton.styleFrom(
                      backgroundColor: AgentTheme.primary,
                      foregroundColor: Colors.white,
                      padding: EdgeInsets.zero,
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(8)),
                    ),
                    icon: const Icon(Icons.check_rounded, size: 16),
                    label: Text(
                      'Approve & commit',
                      style: AgentTypography.fontSans(
                          fontWeight: FontWeight.w600, fontSize: 13),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: SizedBox(
                  height: 38,
                  child: OutlinedButton.icon(
                    onPressed: _reject,
                    style: OutlinedButton.styleFrom(
                      foregroundColor: AgentTheme.textMuted,
                      side: const BorderSide(color: AgentTheme.surfaceBorder),
                      padding: EdgeInsets.zero,
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(8)),
                    ),
                    icon: const Icon(Icons.close_rounded, size: 16),
                    label: Text(
                      'Reject',
                      style: AgentTypography.fontSans(
                          fontWeight: FontWeight.w600, fontSize: 13),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// 4. Accounts Page (account info, saved BYOK keys, log out / switch)
// ---------------------------------------------------------------------------
class AccountsPage extends StatefulWidget {
  final AgentApi api;

  /// Persist a new backend URL and re-run the connect flow (owned by RootGate).
  final Future<void> Function(String url) onReconfigure;
  const AccountsPage(
      {super.key, required this.api, required this.onReconfigure});
  @override
  State<AccountsPage> createState() => _AccountsPageState();
}

class _AccountsPageState extends State<AccountsPage> {
  late Future<List<CredentialInfo>> _creds;
  late Future<List<ProviderConnectionInfo>> _providers;

  @override
  void initState() {
    super.initState();
    _loadData();
  }

  void _loadData() {
    _creds = widget.api.listCredentials();
    _providers = widget.api.listConnectedProviders();
  }

  void _refresh() {
    setState(() {
      _loadData();
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AgentTheme.bg,
      appBar: AppBar(
        title: Text('Connections',
            style: AgentTypography.fontSans(
                fontWeight: FontWeight.w600, fontSize: 15)),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            icon: const Icon(Icons.refresh_rounded,
                size: 20, color: AgentTheme.textMuted),
            onPressed: _refresh,
          ),
        ],
      ),
      body: SafeArea(
        child: FutureBuilder<List<dynamic>>(
          future: Future.wait([_creds, _providers]),
          builder: (context, snap) {
            if (snap.connectionState == ConnectionState.waiting) {
              return const Center(
                child: SizedBox(
                  width: 24,
                  height: 24,
                  child: CircularProgressIndicator(
                    strokeWidth: 2.2,
                    valueColor:
                        AlwaysStoppedAnimation<Color>(AgentTheme.primaryHover),
                  ),
                ),
              );
            }
            final rawCreds = (snap.data != null && snap.data!.isNotEmpty)
                ? (snap.data![0] as List<CredentialInfo>)
                : <CredentialInfo>[];
            final providers = (snap.data != null && snap.data!.length > 1)
                ? (snap.data![1] as List<ProviderConnectionInfo>)
                : <ProviderConnectionInfo>[];

            final byKey = <String, CredentialInfo>{};
            for (final c in rawCreds) {
              byKey['${c.kind}:${c.providerName}'] = c;
            }
            final git = byKey['git_host:github'];
            final oracle = byKey['compute_host:oracle'];

            return ListView(
              padding: const EdgeInsets.fromLTRB(18, 16, 18, 28),
              children: [
                if (snap.hasError)
                  _errorBox('Could not load connections: ${snap.error}'),

                // --- Backend Server Section (dev only; never shown to users) ---
                if (!kReleaseMode) ...[
                  _sectionLabel('BACKEND SERVER'),
                  const SizedBox(height: 10),
                  _serverSlot(),
                  const SizedBox(height: 26),
                ],
                // --- GitHub Section ---
                _sectionLabel('GITHUB'),
                const SizedBox(height: 10),
                _githubSlot(git),

                const SizedBox(height: 26),
                // --- Model Providers Section (Dynamic) ---
                _sectionLabel('MODEL PROVIDERS'),
                const SizedBox(height: 10),
                if (providers.isEmpty)
                  _hintBox('No model connected yet. Add one to start chatting.'),
                for (final p in providers) _connectedProviderTile(p),
                const SizedBox(height: 4),
                _addModelProviderButton(),

                const SizedBox(height: 26),
                // --- Compute Section (Oracle) ---
                _sectionLabel('COMPUTE'),
                const SizedBox(height: 4),
                Text(
                  'Optional: connect Oracle Free Cloud to run heavier or '
                  'long-running coding tasks off-device.',
                  style: AgentTypography.fontSans(
                      color: AgentTheme.textMuted, fontSize: 11.5, height: 1.35),
                ),
                const SizedBox(height: 10),
                _oracleSlot(oracle),
              ],
            );
          },
        ),
      ),
    );
  }

  Widget _sectionLabel(String text) => Text(
        text,
        style: AgentTypography.fontSans(
          color: AgentTheme.textMuted,
          fontSize: 11,
          fontWeight: FontWeight.w700,
          letterSpacing: 0.9,
        ),
      );

  // -------------------------------------------------------------------------
  // Backend server slot
  // -------------------------------------------------------------------------
  Widget _serverSlot() {
    final url = widget.api.baseUrl;
    final insecure = url.startsWith('http://');
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AgentTheme.surface,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: AgentTheme.surfaceBorder),
      ),
      child: Row(
        children: [
          const Icon(Icons.dns_rounded, size: 20, color: AgentTheme.primaryHover),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  url.isEmpty ? 'Not configured' : url,
                  style: AgentTypography.fontMono(
                      color: AgentTheme.textPrimary, fontSize: 12.5),
                ),
                if (insecure) ...[
                  const SizedBox(height: 4),
                  Text(
                    'Insecure (http). Use https for a deployed backend.',
                    style: AgentTypography.fontSans(
                        color: AgentTheme.actionAmber, fontSize: 10.5),
                  ),
                ],
              ],
            ),
          ),
          TextButton(
            onPressed: _editServerUrl,
            style: TextButton.styleFrom(foregroundColor: AgentTheme.primaryHover),
            child: Text('Change',
                style: AgentTypography.fontSans(
                    fontWeight: FontWeight.w600, fontSize: 13)),
          ),
        ],
      ),
    );
  }

  Future<void> _editServerUrl() => showBackendUrlDialog(
        context: context,
        currentUrl: widget.api.baseUrl,
        onSave: widget.onReconfigure,
      );

  // -------------------------------------------------------------------------
  // GitHub & Oracle slots
  // -------------------------------------------------------------------------
  Widget _githubSlot(CredentialInfo? git) {
    if (git != null) {
      return _connectedHostTile(
        title: 'GitHub',
        subtitle: 'Git host · token · ends in ${git.hint}',
        icon: Icons.hub_rounded,
        onDelete: () => _deleteCred(git),
      );
    }
    return _connectButton(
      icon: Icons.hub_rounded,
      label: 'Connect GitHub',
      subtitle: 'Link a personal access token to clone & push repos',
      onTap: _connectGithub,
    );
  }

  Widget _oracleSlot(CredentialInfo? oracle) {
    if (oracle != null) {
      return _connectedHostTile(
        title: 'Oracle Cloud',
        subtitle: 'Compute · ${oracle.label.isNotEmpty ? oracle.label : 'endpoint set'}',
        icon: Icons.cloud_done_rounded,
        onDelete: () => _deleteCred(oracle),
      );
    }
    return _connectButton(
      icon: Icons.cloud_queue_rounded,
      label: 'Connect Oracle Cloud',
      subtitle: 'For complex / long running tasks (optional)',
      onTap: _connectOracle,
    );
  }

  /// Prominent first-time "Connect" button card.
  Widget _connectButton({
    required IconData icon,
    required String label,
    required String subtitle,
    required VoidCallback onTap,
  }) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: AgentTheme.primaryGlow,
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: AgentTheme.primary.withValues(alpha: 0.45)),
        ),
        child: Row(
          children: [
            Container(
              width: 42,
              height: 42,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: AgentTheme.surface,
                borderRadius: BorderRadius.circular(11),
                border: Border.all(color: AgentTheme.surfaceBorder),
              ),
              child: Icon(icon, size: 20, color: AgentTheme.primaryHover),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(label,
                      style: AgentTypography.fontSans(
                          color: AgentTheme.textPrimary,
                          fontSize: 14,
                          fontWeight: FontWeight.w700)),
                  const SizedBox(height: 2),
                  Text(subtitle,
                      style: AgentTypography.fontSans(
                          color: AgentTheme.textMuted, fontSize: 11.5)),
                ],
              ),
            ),
            const Icon(Icons.add_rounded,
                size: 20, color: AgentTheme.primaryHover),
          ],
        ),
      ),
    );
  }

  /// Dynamic Connected Model Provider Card (matches reference UI).
  Widget _connectedProviderTile(ProviderConnectionInfo p) {
    final icon = _iconForProvider(p.provider);
    final subtitle = 'Model provider · API key · ends in ${p.hint}';

    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 13),
      decoration: BoxDecoration(
        color: AgentTheme.surface,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: AgentTheme.surfaceBorder),
      ),
      child: Row(
        children: [
          Container(
            width: 40,
            height: 40,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: AgentTheme.surfaceElevated,
              borderRadius: BorderRadius.circular(11),
              border: Border.all(color: AgentTheme.surfaceBorder),
            ),
            child: Icon(icon, size: 20, color: AgentTheme.primaryHover),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Flexible(
                      child: Text(
                        p.name.isNotEmpty ? p.name : p.provider.toUpperCase(),
                        style: AgentTypography.fontSans(
                            color: AgentTheme.textPrimary,
                            fontSize: 14,
                            fontWeight: FontWeight.w700),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Container(
                      width: 6,
                      height: 6,
                      decoration: const BoxDecoration(
                          color: AgentTheme.success, shape: BoxShape.circle),
                    ),
                    const SizedBox(width: 4),
                    Text('Connected',
                        style: AgentTypography.fontSans(
                            color: AgentTheme.success,
                            fontSize: 10.5,
                            fontWeight: FontWeight.w600)),
                  ],
                ),
                const SizedBox(height: 2),
                Text(
                  subtitle,
                  overflow: TextOverflow.ellipsis,
                  style: AgentTypography.fontSans(
                      color: AgentTheme.textMuted, fontSize: 11.5),
                ),
              ],
            ),
          ),
          IconButton(
            tooltip: 'Disconnect',
            icon: const Icon(Icons.delete_outline_rounded,
                size: 19, color: AgentTheme.error),
            onPressed: () => _deleteProvider(p),
          ),
        ],
      ),
    );
  }

  /// Connected Card for Git / Compute hosts.
  Widget _connectedHostTile({
    required String title,
    required String subtitle,
    required IconData icon,
    required VoidCallback onDelete,
  }) {
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 13),
      decoration: BoxDecoration(
        color: AgentTheme.surface,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: AgentTheme.surfaceBorder),
      ),
      child: Row(
        children: [
          Container(
            width: 40,
            height: 40,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: AgentTheme.surfaceElevated,
              borderRadius: BorderRadius.circular(11),
              border: Border.all(color: AgentTheme.surfaceBorder),
            ),
            child: Icon(icon, size: 20, color: AgentTheme.primaryHover),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Text(title,
                        style: AgentTypography.fontSans(
                            color: AgentTheme.textPrimary,
                            fontSize: 14,
                            fontWeight: FontWeight.w700)),
                    const SizedBox(width: 8),
                    Container(
                      width: 6,
                      height: 6,
                      decoration: const BoxDecoration(
                          color: AgentTheme.success, shape: BoxShape.circle),
                    ),
                    const SizedBox(width: 4),
                    Text('Connected',
                        style: AgentTypography.fontSans(
                            color: AgentTheme.success, fontSize: 10.5)),
                  ],
                ),
                const SizedBox(height: 2),
                Text(subtitle,
                    overflow: TextOverflow.ellipsis,
                    style: AgentTypography.fontSans(
                        color: AgentTheme.textMuted, fontSize: 11.5)),
              ],
            ),
          ),
          IconButton(
            tooltip: 'Disconnect',
            icon: const Icon(Icons.delete_outline_rounded,
                size: 19, color: AgentTheme.error),
            onPressed: onDelete,
          ),
        ],
      ),
    );
  }

  /// "+ Add model provider" Button (matches reference UI).
  Widget _addModelProviderButton() {
    return GestureDetector(
      onTap: _showAddProviderSheet,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 13),
        decoration: BoxDecoration(
          color: AgentTheme.surface,
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: AgentTheme.primary.withValues(alpha: 0.4)),
        ),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            const Icon(Icons.add_rounded,
                size: 19, color: AgentTheme.primaryHover),
            const SizedBox(width: 8),
            Text(
              'Add model provider',
              style: AgentTypography.fontSans(
                  color: AgentTheme.primaryHover,
                  fontSize: 13.5,
                  fontWeight: FontWeight.w600),
            ),
          ],
        ),
      ),
    );
  }

  // -------------------------------------------------------------------------
  // Generic Add-Provider Bottom Sheet (matches reference UI layout)
  // -------------------------------------------------------------------------
  Future<void> _showAddProviderSheet() async {
    List<ProviderCatalogItem> catalog = [];
    try {
      catalog = await widget.api.getProviderCatalog();
    } catch (_) {
      // Fallback local shortcuts if offline
      catalog = [
        ProviderCatalogItem.fromJson({'provider_id': 'openai', 'display_name': 'OpenAI', 'icon': 'auto_awesome', 'key_placeholder': 'sk-...'}),
        ProviderCatalogItem.fromJson({'provider_id': 'anthropic', 'display_name': 'Anthropic', 'icon': 'psychology', 'key_placeholder': 'sk-ant-...'}),
        ProviderCatalogItem.fromJson({'provider_id': 'gemini', 'display_name': 'Google Gemini', 'icon': 'hexagon', 'key_placeholder': 'AIzaSy...'}),
        ProviderCatalogItem.fromJson({'provider_id': 'groq', 'display_name': 'Groq', 'icon': 'bolt', 'key_placeholder': 'gsk_...'}),
        ProviderCatalogItem.fromJson({'provider_id': 'mistral', 'display_name': 'Mistral AI', 'icon': 'wind_power'}),
        ProviderCatalogItem.fromJson({'provider_id': 'deepseek', 'display_name': 'DeepSeek', 'icon': 'explore'}),
        ProviderCatalogItem.fromJson({'provider_id': 'openrouter', 'display_name': 'OpenRouter', 'icon': 'route'}),
        ProviderCatalogItem.fromJson({'provider_id': 'ollama', 'display_name': 'Ollama (Local)', 'icon': 'terminal'}),
      ];
    }

    if (!mounted) return;

    await showModalBottomSheet(
      context: context,
      backgroundColor: AgentTheme.surface,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(20))),
      builder: (ctx) => SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 18, 20, 24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Center(
                child: Container(
                  width: 36,
                  height: 4,
                  margin: const EdgeInsets.only(bottom: 14),
                  decoration: BoxDecoration(
                    color: AgentTheme.surfaceBorder,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),
              Text(
                'Add a provider',
                style: AgentTypography.fontSans(
                  color: AgentTheme.textPrimary,
                  fontSize: 16,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 16),

              // Option 1: Generic Auto-Detect API Key
              _sheetActionCard(
                icon: Icons.auto_awesome_rounded,
                title: 'Connect API',
                subtitle: 'Automatically detect provider from API key',
                highlight: true,
                onTap: () {
                  Navigator.of(ctx).pop();
                  _showAutoDetectDialog();
                },
              ),
              const SizedBox(height: 10),

              // Option 2: Generic Custom / OpenAI-Compatible Endpoint
              _sheetActionCard(
                icon: Icons.tune_rounded,
                title: 'Custom / OpenAI-compatible API',
                subtitle: 'Enter custom endpoint URL + API key (Ollama, vLLM, DeepSeek...)',
                onTap: () {
                  Navigator.of(ctx).pop();
                  _showCustomEndpointDialog();
                },
              ),
              const SizedBox(height: 20),

              // Popular Shortcuts Section
              Text(
                'POPULAR SHORTCUTS',
                style: AgentTypography.fontSans(
                  color: AgentTheme.textMuted,
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 0.9,
                ),
              ),
              const SizedBox(height: 8),

              for (final item in catalog.where((c) => !c.isCustom))
                ListTile(
                  contentPadding: const EdgeInsets.symmetric(horizontal: 4, vertical: 2),
                  leading: Container(
                    width: 34,
                    height: 34,
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      color: AgentTheme.surfaceElevated,
                      borderRadius: BorderRadius.circular(9),
                      border: Border.all(color: AgentTheme.surfaceBorder),
                    ),
                    child: Icon(_iconForProvider(item.providerId),
                        size: 18, color: AgentTheme.primaryHover),
                  ),
                  title: Text(
                    item.displayName,
                    style: AgentTypography.fontSans(
                        color: AgentTheme.textPrimary,
                        fontSize: 14,
                        fontWeight: FontWeight.w600),
                  ),
                  subtitle: item.description.isNotEmpty
                      ? Text(
                          item.description,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: AgentTypography.fontSans(
                              color: AgentTheme.textMuted, fontSize: 11),
                        )
                      : null,
                  trailing: const Icon(Icons.chevron_right_rounded,
                      size: 18, color: AgentTheme.textMuted),
                  onTap: () {
                    Navigator.of(ctx).pop();
                    _showConnectSpecificProviderDialog(item);
                  },
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _sheetActionCard({
    required IconData icon,
    required String title,
    required String subtitle,
    required VoidCallback onTap,
    bool highlight = false,
  }) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        decoration: BoxDecoration(
          color: highlight ? AgentTheme.primaryGlow : AgentTheme.surfaceElevated,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(
              color: highlight
                  ? AgentTheme.primary.withValues(alpha: 0.5)
                  : AgentTheme.surfaceBorder),
        ),
        child: Row(
          children: [
            Container(
              width: 38,
              height: 38,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: AgentTheme.surface,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: AgentTheme.surfaceBorder),
              ),
              child: Icon(icon, size: 20, color: AgentTheme.primaryHover),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: AgentTypography.fontSans(
                      color: AgentTheme.textPrimary,
                      fontSize: 13.5,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    subtitle,
                    style: AgentTypography.fontSans(
                      color: AgentTheme.textMuted,
                      fontSize: 11.5,
                    ),
                  ),
                ],
              ),
            ),
            const Icon(Icons.arrow_forward_ios_rounded,
                size: 14, color: AgentTheme.primaryHover),
          ],
        ),
      ),
    );
  }

  // -------------------------------------------------------------------------
  // Connect Dialogs: Auto-Detect, Custom Endpoint, and Shortcut
  // -------------------------------------------------------------------------

  /// Auto-Detect Flow: user pastes API key, backend detects and connects.
  Future<void> _showAutoDetectDialog() async {
    final keyCtl = TextEditingController();
    String? statusMsg;
    bool isDetecting = false;

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          return AlertDialog(
            backgroundColor: AgentTheme.surface,
            shape: const RoundedRectangleBorder(
                borderRadius: BorderRadius.all(Radius.circular(16)),
                side: BorderSide(color: AgentTheme.surfaceBorder)),
            title: Text('Connect API',
                style: AgentTypography.fontSans(
                    color: AgentTheme.textPrimary,
                    fontSize: 16,
                    fontWeight: FontWeight.w700)),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Paste your API key. We will automatically detect the provider, validate credentials, and discover available models.',
                  style: AgentTypography.fontSans(
                      color: AgentTheme.textMuted, fontSize: 12, height: 1.35),
                ),
                const SizedBox(height: 14),
                _dialogField(
                  keyCtl,
                  'Paste API key (e.g. sk-..., sk-ant-..., AIzaSy...)',
                  obscure: true,
                  autofocus: true,
                ),
                if (statusMsg != null) ...[
                  const SizedBox(height: 10),
                  Text(
                    statusMsg!,
                    style: AgentTypography.fontSans(
                        color: statusMsg!.startsWith('Error')
                            ? AgentTheme.error
                            : AgentTheme.primaryHover,
                        fontSize: 11.5),
                  ),
                ],
                if (isDetecting) ...[
                  const SizedBox(height: 12),
                  const Center(
                    child: SizedBox(
                      width: 20,
                      height: 20,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        valueColor:
                            AlwaysStoppedAnimation<Color>(AgentTheme.primaryHover),
                      ),
                    ),
                  ),
                ],
              ],
            ),
            actions: [
              TextButton(
                onPressed: isDetecting ? null : () => Navigator.of(ctx).pop(),
                child: Text('Cancel',
                    style: AgentTypography.fontSans(color: AgentTheme.textMuted)),
              ),
              TextButton(
                onPressed: isDetecting
                    ? null
                    : () async {
                        final key = keyCtl.text.trim();
                        if (key.isEmpty) return;

                        setDialogState(() {
                          isDetecting = true;
                          statusMsg = 'Detecting provider & discovering models…';
                        });

                        try {
                          final res = await widget.api.detectProvider(key);
                          if (res.detected && res.providerId != null) {
                            // Automatically connect detected provider!
                            await widget.api.connectProvider(
                              providerId: res.providerId!,
                              apiKey: key,
                              name: res.name,
                              baseUrl: res.baseUrl,
                            );
                            if (ctx.mounted) Navigator.of(ctx).pop();
                            _refresh();
                            if (mounted) {
                              ScaffoldMessenger.of(context).showSnackBar(
                                SnackBar(
                                  content: Text(
                                    'Connected ${res.name ?? res.providerId} (${res.models.length} models available)',
                                  ),
                                ),
                              );
                            }
                          } else {
                            // Unrecognized format -> Switch to fallback selector dialog
                            if (ctx.mounted) Navigator.of(ctx).pop();
                            _showFallbackProviderDialog(key);
                          }
                        } catch (e) {
                          setDialogState(() {
                            isDetecting = false;
                            statusMsg = 'Error: $e';
                          });
                        }
                      },
                child: Text('Detect & Connect',
                    style: AgentTypography.fontSans(
                        color: AgentTheme.primaryHover,
                        fontWeight: FontWeight.w700)),
              ),
            ],
          );
        },
      ),
    );
  }

  /// Fallback dialog when key cannot be auto-detected by prefix alone.
  Future<void> _showFallbackProviderDialog(String initialKey) async {
    final keyCtl = TextEditingController(text: initialKey);
    final endpointCtl = TextEditingController();
    String selectedProvider = 'openai_compatible';
    bool isSaving = false;

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          return AlertDialog(
            backgroundColor: AgentTheme.surface,
            shape: const RoundedRectangleBorder(
                borderRadius: BorderRadius.all(Radius.circular(16)),
                side: BorderSide(color: AgentTheme.surfaceBorder)),
            title: Text('Select Provider Type',
                style: AgentTypography.fontSans(
                    color: AgentTheme.textPrimary,
                    fontSize: 15,
                    fontWeight: FontWeight.w700)),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'The provider could not be recognized automatically from the key format. Please specify the provider type or custom endpoint:',
                  style: AgentTypography.fontSans(
                      color: AgentTheme.textMuted, fontSize: 11.5, height: 1.35),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: selectedProvider,
                  dropdownColor: AgentTheme.surfaceElevated,
                  style: AgentTypography.fontSans(
                      color: AgentTheme.textPrimary, fontSize: 13),
                  decoration: InputDecoration(
                    labelText: 'Provider / API Type',
                    labelStyle: AgentTypography.fontSans(
                        color: AgentTheme.textMuted, fontSize: 12),
                    enabledBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(10),
                      borderSide:
                          const BorderSide(color: AgentTheme.surfaceBorder),
                    ),
                    focusedBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(10),
                      borderSide: const BorderSide(
                          color: AgentTheme.primaryHover, width: 1.5),
                    ),
                  ),
                  items: const [
                    DropdownMenuItem(
                        value: 'openai_compatible',
                        child: Text('Custom / OpenAI-Compatible')),
                    DropdownMenuItem(value: 'openai', child: Text('OpenAI')),
                    DropdownMenuItem(value: 'anthropic', child: Text('Anthropic')),
                    DropdownMenuItem(value: 'gemini', child: Text('Google Gemini')),
                    DropdownMenuItem(value: 'groq', child: Text('Groq')),
                    DropdownMenuItem(value: 'mistral', child: Text('Mistral AI')),
                    DropdownMenuItem(value: 'deepseek', child: Text('DeepSeek')),
                    DropdownMenuItem(value: 'openrouter', child: Text('OpenRouter')),
                    DropdownMenuItem(value: 'ollama', child: Text('Ollama')),
                  ],
                  onChanged: (v) {
                    if (v != null) setDialogState(() => selectedProvider = v);
                  },
                ),
                if (selectedProvider == 'openai_compatible' ||
                    selectedProvider == 'ollama') ...[
                  const SizedBox(height: 10),
                  _dialogField(
                    endpointCtl,
                    selectedProvider == 'ollama'
                        ? 'http://localhost:11434/v1'
                        : 'Base URL (https://…/v1)',
                    obscure: false,
                  ),
                ],
                const SizedBox(height: 10),
                _dialogField(keyCtl, 'API Key', obscure: true),
              ],
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(ctx).pop(),
                child: Text('Cancel',
                    style: AgentTypography.fontSans(color: AgentTheme.textMuted)),
              ),
              TextButton(
                onPressed: isSaving
                    ? null
                    : () async {
                        final key = keyCtl.text.trim();
                        final base = endpointCtl.text.trim();
                        setDialogState(() => isSaving = true);
                        try {
                          await widget.api.connectProvider(
                            providerId: selectedProvider,
                            apiKey: key,
                            baseUrl: base.isNotEmpty ? base : null,
                          );
                          if (ctx.mounted) Navigator.of(ctx).pop();
                          _refresh();
                          if (mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(
                                  content: Text('Provider connected successfully.')),
                            );
                          }
                        } catch (e) {
                          if (mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(content: Text('Connect failed: $e')),
                            );
                          }
                        } finally {
                          setDialogState(() => isSaving = false);
                        }
                      },
                child: Text('Connect',
                    style: AgentTypography.fontSans(
                        color: AgentTheme.primaryHover,
                        fontWeight: FontWeight.w700)),
              ),
            ],
          );
        },
      ),
    );
  }

  /// Custom Endpoint Flow: user inputs Base URL + API Key (Ollama, vLLM, DeepSeek...)
  Future<void> _showCustomEndpointDialog() async {
    final endpointCtl = TextEditingController();
    final keyCtl = TextEditingController();
    final nameCtl = TextEditingController();
    bool isSaving = false;

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          return AlertDialog(
            backgroundColor: AgentTheme.surface,
            shape: const RoundedRectangleBorder(
                borderRadius: BorderRadius.all(Radius.circular(16)),
                side: BorderSide(color: AgentTheme.surfaceBorder)),
            title: Text('Custom / OpenAI-compatible API',
                style: AgentTypography.fontSans(
                    color: AgentTheme.textPrimary,
                    fontSize: 15,
                    fontWeight: FontWeight.w700)),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Connect any service that provides an OpenAI-compatible API (Ollama, vLLM, OpenRouter, DeepSeek, Together, LMStudio, etc.).',
                  style: AgentTypography.fontSans(
                      color: AgentTheme.textMuted, fontSize: 11.5, height: 1.35),
                ),
                const SizedBox(height: 12),
                _dialogField(
                  endpointCtl,
                  'Base URL (e.g. http://localhost:11434/v1)',
                  obscure: false,
                  autofocus: true,
                ),
                const SizedBox(height: 10),
                _dialogField(
                  keyCtl,
                  'API key (leave empty if unauthenticated)',
                  obscure: true,
                ),
                const SizedBox(height: 10),
                _dialogField(
                  nameCtl,
                  'Display name (e.g. Local Llama 3)',
                  obscure: false,
                ),
              ],
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(ctx).pop(),
                child: Text('Cancel',
                    style: AgentTypography.fontSans(color: AgentTheme.textMuted)),
              ),
              TextButton(
                onPressed: isSaving
                    ? null
                    : () async {
                        final base = endpointCtl.text.trim();
                        final key = keyCtl.text.trim();
                        final name = nameCtl.text.trim();
                        if (base.isEmpty) return;

                        setDialogState(() => isSaving = true);
                        try {
                          await widget.api.connectProvider(
                            providerId: 'openai_compatible',
                            apiKey: key,
                            baseUrl: base,
                            name: name.isNotEmpty ? name : 'Custom API',
                          );
                          if (ctx.mounted) Navigator.of(ctx).pop();
                          _refresh();
                          if (mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(
                                content: Text(
                                  'Connected ${name.isNotEmpty ? name : "Custom API"}.',
                                ),
                              ),
                            );
                          }
                        } catch (e) {
                          if (mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(content: Text('Could not connect: $e')),
                            );
                          }
                        } finally {
                          setDialogState(() => isSaving = false);
                        }
                      },
                child: Text('Connect',
                    style: AgentTypography.fontSans(
                        color: AgentTheme.primaryHover,
                        fontWeight: FontWeight.w700)),
              ),
            ],
          );
        },
      ),
    );
  }

  /// Specific Provider Shortcut Flow: one-tap prefilled dialog.
  Future<void> _showConnectSpecificProviderDialog(ProviderCatalogItem p) async {
    final keyCtl = TextEditingController();
    final customBaseCtl = TextEditingController(text: p.defaultBaseUrl ?? '');
    bool isSaving = false;

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          return AlertDialog(
            backgroundColor: AgentTheme.surface,
            shape: const RoundedRectangleBorder(
                borderRadius: BorderRadius.all(Radius.circular(16)),
                side: BorderSide(color: AgentTheme.surfaceBorder)),
            title: Row(
              children: [
                Icon(_iconForProvider(p.providerId),
                    size: 20, color: AgentTheme.primaryHover),
                const SizedBox(width: 8),
                Text('Connect ${p.displayName}',
                    style: AgentTypography.fontSans(
                        color: AgentTheme.textPrimary,
                        fontSize: 15,
                        fontWeight: FontWeight.w700)),
              ],
            ),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (p.description.isNotEmpty) ...[
                  Text(
                    p.description,
                    style: AgentTypography.fontSans(
                        color: AgentTheme.textMuted, fontSize: 11.5),
                  ),
                  const SizedBox(height: 12),
                ],
                _dialogField(
                  keyCtl,
                  p.keyPlaceholder.isNotEmpty ? p.keyPlaceholder : 'Paste API key',
                  obscure: true,
                  autofocus: true,
                ),
                if (p.providerId == 'ollama') ...[
                  const SizedBox(height: 10),
                  _dialogField(
                    customBaseCtl,
                    'Ollama Host URL',
                    obscure: false,
                  ),
                ],
              ],
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(ctx).pop(),
                child: Text('Cancel',
                    style: AgentTypography.fontSans(color: AgentTheme.textMuted)),
              ),
              TextButton(
                onPressed: isSaving
                    ? null
                    : () async {
                        final key = keyCtl.text.trim();
                        final base = customBaseCtl.text.trim();
                        if (p.providerId != 'ollama' && key.isEmpty) return;

                        setDialogState(() => isSaving = true);
                        try {
                          await widget.api.connectProvider(
                            providerId: p.providerId,
                            apiKey: key,
                            baseUrl: base.isNotEmpty ? base : p.defaultBaseUrl,
                            name: p.displayName,
                          );
                          if (ctx.mounted) Navigator.of(ctx).pop();
                          _refresh();
                          if (mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(content: Text('${p.displayName} connected.')),
                            );
                          }
                        } catch (e) {
                          if (mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(content: Text('Failed: $e')),
                            );
                          }
                        } finally {
                          setDialogState(() => isSaving = false);
                        }
                      },
                child: Text('Connect',
                    style: AgentTypography.fontSans(
                        color: AgentTheme.primaryHover,
                        fontWeight: FontWeight.w700)),
              ),
            ],
          );
        },
      ),
    );
  }

  // -------------------------------------------------------------------------
  // GitHub & Oracle connect dialogs
  // -------------------------------------------------------------------------
  Future<void> _connectGithub() async {
    final pat = await _promptSecret(
        title: 'Connect GitHub', hint: 'Paste a GitHub personal access token');
    if (pat == null || pat.isEmpty) return;
    try {
      await widget.api.addCredential(
          kind: 'git_host', providerName: 'github', secret: pat, label: 'default');
      _refresh();
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('GitHub connected.')));
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text('Could not connect GitHub: $e')));
    }
  }

  Future<void> _connectOracle() async {
    final endpointCtl = TextEditingController();
    final tokenCtl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AgentTheme.surface,
        shape: const RoundedRectangleBorder(
            borderRadius: BorderRadius.all(Radius.circular(16)),
            side: BorderSide(color: AgentTheme.surfaceBorder)),
        title: Text('Connect Oracle Cloud',
            style: AgentTypography.fontSans(
                color: AgentTheme.textPrimary, fontWeight: FontWeight.w600)),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            _dialogField(endpointCtl, 'Endpoint URL (https://…)', obscure: false),
            const SizedBox(height: 12),
            _dialogField(tokenCtl, 'Access token', obscure: true),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text('Cancel',
                style: AgentTypography.fontSans(color: AgentTheme.textMuted)),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text('Connect',
                style: AgentTypography.fontSans(
                    color: AgentTheme.primaryHover, fontWeight: FontWeight.w600)),
          ),
        ],
      ),
    );
    if (ok != true) return;
    final endpoint = endpointCtl.text.trim();
    final token = tokenCtl.text.trim();
    if (endpoint.isEmpty || token.isEmpty) return;
    try {
      await widget.api.addCredential(
          kind: 'compute_host', providerName: 'oracle', secret: token, label: endpoint);
      _refresh();
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Oracle Cloud connected.')));
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text('Could not connect Oracle Cloud: $e')));
    }
  }

  Future<String?> _promptSecret({required String title, required String hint}) {
    final ctl = TextEditingController();
    return showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AgentTheme.surface,
        shape: const RoundedRectangleBorder(
            borderRadius: BorderRadius.all(Radius.circular(16)),
            side: BorderSide(color: AgentTheme.surfaceBorder)),
        title: Text(title,
            style: AgentTypography.fontSans(
                color: AgentTheme.textPrimary, fontWeight: FontWeight.w600)),
        content: _dialogField(ctl, hint, obscure: true, autofocus: true),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: Text('Cancel',
                style: AgentTypography.fontSans(color: AgentTheme.textMuted)),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(ctl.text.trim()),
            child: Text('Connect',
                style: AgentTypography.fontSans(
                    color: AgentTheme.primaryHover, fontWeight: FontWeight.w600)),
          ),
        ],
      ),
    );
  }

  Widget _dialogField(TextEditingController ctl, String hint,
      {bool obscure = false, bool autofocus = false}) {
    return TextField(
      controller: ctl,
      obscureText: obscure,
      autofocus: autofocus,
      style:
          AgentTypography.fontMono(color: AgentTheme.textPrimary, fontSize: 13.5),
      decoration: InputDecoration(
        hintText: hint,
        hintStyle:
            AgentTypography.fontMono(color: AgentTheme.textMuted, fontSize: 12),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(10),
          borderSide: const BorderSide(color: AgentTheme.surfaceBorder),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(10),
          borderSide:
              const BorderSide(color: AgentTheme.primaryHover, width: 1.5),
        ),
      ),
    );
  }

  // -------------------------------------------------------------------------
  // Disconnect & Delete flows
  // -------------------------------------------------------------------------
  Future<void> _deleteProvider(ProviderConnectionInfo p) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AgentTheme.surface,
        shape: const RoundedRectangleBorder(
            borderRadius: BorderRadius.all(Radius.circular(16)),
            side: BorderSide(color: AgentTheme.surfaceBorder)),
        title: Text('Disconnect?',
            style: AgentTypography.fontSans(
                color: AgentTheme.textPrimary, fontWeight: FontWeight.w600)),
        content: Text(
          'Disconnect ${p.name}? You can reconnect anytime.',
          style: AgentTypography.fontSans(
              color: AgentTheme.textSecondary, fontSize: 13),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text('Cancel',
                style: AgentTypography.fontSans(color: AgentTheme.textMuted)),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text('Disconnect',
                style: AgentTypography.fontSans(color: AgentTheme.error)),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    try {
      await widget.api.deleteProviderConnection(p.id);
      _refresh();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text('Disconnect failed: $e')));
    }
  }

  Future<void> _deleteCred(CredentialInfo c) async {
    final name = c.kind == 'git_host' ? 'GitHub' : 'Oracle Cloud';
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AgentTheme.surface,
        shape: const RoundedRectangleBorder(
            borderRadius: BorderRadius.all(Radius.circular(16)),
            side: BorderSide(color: AgentTheme.surfaceBorder)),
        title: Text('Disconnect?',
            style: AgentTypography.fontSans(
                color: AgentTheme.textPrimary, fontWeight: FontWeight.w600)),
        content: Text(
          'Disconnect $name? You can reconnect anytime.',
          style: AgentTypography.fontSans(
              color: AgentTheme.textSecondary, fontSize: 13),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text('Cancel',
                style: AgentTypography.fontSans(color: AgentTheme.textMuted)),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text('Disconnect',
                style: AgentTypography.fontSans(color: AgentTheme.error)),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    try {
      await widget.api.deleteCredential(c.id);
      _refresh();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text('Disconnect failed: $e')));
    }
  }

  IconData _iconForProvider(String? providerId) {
    final p = (providerId ?? '').toLowerCase();
    if (p.contains('gemini') || p.contains('google')) return Icons.hexagon_rounded;
    if (p.contains('anthropic') || p.contains('claude')) return Icons.psychology_rounded;
    if (p.contains('openai') || p.contains('gpt')) return Icons.auto_awesome_rounded;
    if (p.contains('groq')) return Icons.bolt_rounded;
    if (p.contains('openrouter')) return Icons.alt_route_rounded;
    if (p.contains('ollama')) return Icons.terminal_rounded;
    if (p.contains('mistral')) return Icons.air_rounded;
    if (p.contains('deepseek')) return Icons.explore_rounded;
    if (p.contains('custom') || p.contains('compatible')) return Icons.tune_rounded;
    return Icons.bolt_rounded;
  }

  Widget _hintBox(String text) => _box(text, AgentTheme.textMuted, AgentTheme.surface, AgentTheme.surfaceBorder);
  Widget _errorBox(String text) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: _box(text, AgentTheme.error, AgentTheme.errorBg,
            AgentTheme.error.withValues(alpha: 0.4)),
      );

  Widget _box(String text, Color fg, Color bg, Color border) => Container(
        width: double.infinity,
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: bg,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: border),
        ),
        child: Text(text,
            style: AgentTypography.fontSans(color: fg, fontSize: 12.5, height: 1.35)),
      );
}

// ---------------------------------------------------------------------------
// 5. Chat tab — plain conversational chat (ChatGPT / Gemini style)
// ---------------------------------------------------------------------------
class _ChatMsg {
  final String role; // 'user' | 'assistant'
  String text;
  _ChatMsg(this.role, this.text);
}

class ConversationPage extends StatefulWidget {
  final AgentApi api;

  /// When set (opened from History), the page loads and continues this thread.
  final String? initialThreadId;
  const ConversationPage({super.key, required this.api, this.initialThreadId});
  @override
  State<ConversationPage> createState() => _ConversationPageState();
}

class _ConversationPageState extends State<ConversationPage> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  final List<_ChatMsg> _messages = [];
  bool _sending = false;
  String? _error;

  /// Server-side thread id for the current conversation (null = new thread).
  String? _threadId;

  /// Connected LLM providers and current selection.
  List<ProviderConnectionInfo> _connectedProviders = [];
  bool _loadingModels = true;
  String? _provider;
  String? _model;

  static const _suggestions = [
    'Explain a tricky concept simply',
    'Draft an email for me',
    'Give me ideas for a weekend project',
    'Summarize this text',
  ];

  @override
  void initState() {
    super.initState();
    _loadConnected();
    if (widget.initialThreadId != null) _loadThread(widget.initialThreadId!);
  }

  Future<void> _loadThread(String id) async {
    try {
      final t = await widget.api.getThread(id);
      if (!mounted) return;
      setState(() {
        _threadId = id;
        _messages
          ..clear()
          ..addAll(t.messages.map((m) => _ChatMsg(m['role']!, m['content']!)));
      });
      _scrollDown();
    } catch (e) {
      if (mounted) setState(() => _error = 'Could not load chat: $e');
    }
  }

  Future<void> _loadConnected() async {
    try {
      final providers = await widget.api.listConnectedProviders();
      if (!mounted) return;
      setState(() {
        _connectedProviders = providers;
        _loadingModels = false;
        if (providers.isNotEmpty) {
          if (_provider == null ||
              !_connectedProviders.any((p) => p.providerId == _provider)) {
            _provider = providers.first.providerId;
            _model = providers.first.models.isNotEmpty
                ? providers.first.models.first
                : 'gpt-4o-mini';
          }
        }
      });
    } catch (_) {
      if (mounted) setState(() => _loadingModels = false);
    }
  }

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _newChat() {
    setState(() {
      _messages.clear();
      _threadId = null;
      _error = null;
      _input.clear();
    });
  }

  String _cleanErrorText(String raw) {
    if (raw.contains('<!DOCTYPE') || raw.toLowerCase().contains('<html')) {
      return 'Provider endpoint returned an error (HTML response). Please check your API key, model selection, or endpoint.';
    }
    var cleaned = raw.replaceAll('Model call failed: Model call failed: ', '');
    cleaned = cleaned.replaceAll('Model call failed: ', '');
    if (cleaned.startsWith('AgentApiException: ')) {
      cleaned = cleaned.replaceFirst('AgentApiException: ', '');
    }
    if (cleaned.length > 280) {
      cleaned = '${cleaned.substring(0, 277)}...';
    }
    return cleaned;
  }


  // Distance from the bottom (px) within which we still consider the user to be
  // "following" the conversation and auto-scroll on new content.
  static const _autoScrollThreshold = 140.0;

  /// Auto-scroll to the newest content, but ONLY if the user was already near
  /// the bottom. Position is sampled synchronously (before the added content is
  /// laid out) so a user who has scrolled up to read history is never yanked
  /// back down. First render (no clients yet) counts as "near bottom".
  void _scrollDown() {
    final wasNearBottom = !_scroll.hasClients ||
        (_scroll.position.maxScrollExtent - _scroll.offset) <=
            _autoScrollThreshold;
    if (!wasNearBottom) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scroll.hasClients) return;
      _scroll.animateTo(
        _scroll.position.maxScrollExtent,
        duration: const Duration(milliseconds: 200),
        curve: Curves.easeOut,
      );
    });
  }

  Future<void> _send([String? preset]) async {
    final text = (preset ?? _input.text).trim();
    if (text.isEmpty || _sending) return;
    _input.clear();
    setState(() {
      _messages.add(_ChatMsg('user', text));
      _sending = true;
      _error = null;
    });
    _scrollDown();

    try {
      // Server persists the thread; we pass the running thread id so the whole
      // conversation lands in History.
      final res = await widget.api.chat(text,
          threadId: _threadId, provider: _provider, model: _model);
      if (!mounted) return;
      setState(() {
        _threadId = res.threadId;
        _messages.add(_ChatMsg('assistant', res.content));
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _sending = false);
      _scrollDown();
    }
  }

  @override
  Widget build(BuildContext context) {
    final empty = _messages.isEmpty;
    return Scaffold(
      backgroundColor: AgentTheme.bg,
      appBar: AppBar(
        title: Text('Chat',
            style: AgentTypography.fontSans(
                fontWeight: FontWeight.w600, fontSize: 15)),
        actions: [
          if (!empty)
            IconButton(
              tooltip: 'New chat',
              icon: const Icon(Icons.edit_square,
                  size: 19, color: AgentTheme.textMuted),
              onPressed: _newChat,
            ),
        ],
      ),
      body: Column(
        children: [
          Expanded(
            child: empty ? _emptyState() : _messageList(),
          ),
          if (_error != null)
            Container(
              width: double.infinity,
              margin: const EdgeInsets.fromLTRB(12, 0, 12, 6),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              decoration: BoxDecoration(
                color: AgentTheme.errorBg,
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: AgentTheme.error.withValues(alpha: 0.4)),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.error_outline_rounded,
                      size: 18, color: AgentTheme.error),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      _cleanErrorText(_error!),
                      maxLines: 4,
                      overflow: TextOverflow.ellipsis,
                      style: AgentTypography.fontSans(
                          color: AgentTheme.error, fontSize: 12.5, height: 1.35),
                    ),
                  ),
                  const SizedBox(width: 6),
                  GestureDetector(
                    onTap: () => setState(() => _error = null),
                    child: const Icon(Icons.close_rounded,
                        size: 16, color: AgentTheme.textMuted),
                  ),
                ],
              ),
            ),
          _composer(),
        ],
      ),
    );
  }

  Widget _emptyState() {
    return SingleChildScrollView(
      padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 40),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          const SizedBox(height: 40),
          Container(
            width: 66,
            height: 66,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              gradient: const LinearGradient(
                colors: [AgentTheme.primary, Color(0xFF00E5A3)],
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
              ),
              borderRadius: BorderRadius.circular(20),
              boxShadow: [
                BoxShadow(
                  color: AgentTheme.primary.withValues(alpha: 0.35),
                  blurRadius: 22,
                  spreadRadius: 1,
                ),
              ],
            ),
            child: const Icon(Icons.auto_awesome_rounded,
                color: Colors.white, size: 30),
          ),
          const SizedBox(height: 20),
          Text(
            'How can I help?',
            style: AgentTypography.fontSans(
              fontSize: 22,
              fontWeight: FontWeight.w700,
              color: AgentTheme.textPrimary,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            'Ask me anything — I use your connected model.',
            textAlign: TextAlign.center,
            style: AgentTypography.fontSans(
                fontSize: 13, color: AgentTheme.textMuted),
          ),
          const SizedBox(height: 28),
          Wrap(
            spacing: 10,
            runSpacing: 10,
            alignment: WrapAlignment.center,
            children: [
              for (final s in _suggestions)
                GestureDetector(
                  onTap: () => _send(s),
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                        horizontal: 14, vertical: 10),
                    decoration: BoxDecoration(
                      color: AgentTheme.surface,
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(color: AgentTheme.surfaceBorder),
                    ),
                    child: Text(
                      s,
                      style: AgentTypography.fontSans(
                        fontSize: 12.5,
                        color: AgentTheme.textSecondary,
                      ),
                    ),
                  ),
                ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _messageList() {
    return ListView.builder(
      controller: _scroll,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      itemCount: _messages.length + (_sending ? 1 : 0),
      itemBuilder: (context, i) {
        if (i >= _messages.length) return _typingRow();
        final m = _messages[i];
        return m.role == 'user' ? _userMsg(m) : _assistantMsg(m);
      },
    );
  }

  Widget _userMsg(_ChatMsg m) {
    return Align(
      alignment: Alignment.centerRight,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 5),
        padding: const EdgeInsets.symmetric(horizontal: 15, vertical: 11),
        constraints: BoxConstraints(
            maxWidth: MediaQuery.of(context).size.width * 0.82),
        decoration: BoxDecoration(
          color: AgentTheme.primary,
          borderRadius: const BorderRadius.only(
            topLeft: Radius.circular(18),
            topRight: Radius.circular(18),
            bottomLeft: Radius.circular(18),
            bottomRight: Radius.circular(4),
          ),
        ),
        child: Text(
          m.text,
          style: AgentTypography.fontSans(
              color: Colors.white, fontSize: 14.5, height: 1.35),
        ),
      ),
    );
  }

  Widget _assistantMsg(_ChatMsg m) {
    return Container(
      margin: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _assistantAvatar(),
          const SizedBox(width: 10),
          Expanded(
            child: GptMarkdown(
              m.text,
              style: AgentTypography.fontSans(
                color: AgentTheme.textPrimary,
                fontSize: 14.5,
                height: 1.45,
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _assistantAvatar() {
    return Container(
      width: 28,
      height: 28,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [AgentTheme.primary, Color(0xFF00E5A3)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(9),
      ),
      child: const Icon(Icons.auto_awesome_rounded,
          color: Colors.white, size: 15),
    );
  }

  Widget _typingRow() {
    return Container(
      margin: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _assistantAvatar(),
          const SizedBox(width: 10),
          const Padding(
            padding: EdgeInsets.only(top: 4),
            child: SizedBox(
              width: 16,
              height: 16,
              child: CircularProgressIndicator(
                strokeWidth: 2,
                valueColor:
                    AlwaysStoppedAnimation<Color>(AgentTheme.primaryHover),
              ),
            ),
          ),
        ],
      ),
    );
  }

  /// Compact model selector shown inside the composer. Lists only connected
  /// providers/models; tapping opens a bottom-sheet picker.
  Widget _modelSelector() {
    if (_loadingModels) {
      return Text('Loading models…',
          style: AgentTypography.fontSans(
              color: AgentTheme.textMuted, fontSize: 11.5));
    }
    if (_connectedProviders.isEmpty) {
      return GestureDetector(
        onTap: _pickModel,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
          decoration: BoxDecoration(
            color: AgentTheme.actionAmber.withValues(alpha: 0.12),
            borderRadius: BorderRadius.circular(20),
            border: Border.all(color: AgentTheme.actionAmber.withValues(alpha: 0.35)),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.add_circle_outline_rounded,
                  size: 13, color: AgentTheme.actionAmber),
              const SizedBox(width: 5),
              Text(
                'Connect model provider',
                style: AgentTypography.fontSans(
                    color: AgentTheme.actionAmber,
                    fontSize: 11.5,
                    fontWeight: FontWeight.w600),
              ),
            ],
          ),
        ),
      );
    }
    final p = _connectedProviders
        .where((x) => x.providerId == _provider)
        .firstOrNull;
    final label = p?.name ?? (_provider ?? 'Model');
    return GestureDetector(
      onTap: _pickModel,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(
          color: AgentTheme.surfaceElevated,
          borderRadius: BorderRadius.circular(20),
          border: Border.all(color: AgentTheme.surfaceBorder),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(iconForProvider(_provider),
                size: 13, color: AgentTheme.primaryHover),
            const SizedBox(width: 5),
            Text(
              '$label · ${_model ?? ""}',
              style: AgentTypography.fontSans(
                  color: AgentTheme.textSecondary,
                  fontSize: 11.5,
                  fontWeight: FontWeight.w500),
            ),
            const SizedBox(width: 3),
            const Icon(Icons.keyboard_arrow_down_rounded,
                size: 15, color: AgentTheme.textMuted),
          ],
        ),
      ),
    );
  }

  Future<void> _pickModel() async {
    await _loadConnected();
    if (!mounted) return;
    final sel = await showModelPickerSheet(
      context: context,
      providers: _connectedProviders,
      currentProvider: _provider,
      currentModel: _model,
    );
    if (sel != null && mounted) {
      setState(() {
        _provider = sel['provider'];
        _model = sel['model'];
      });
    }
  }

  Widget _composer() {
    return SafeArea(
      top: false,
      child: Container(
        padding: const EdgeInsets.fromLTRB(12, 6, 12, 10),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
          decoration: BoxDecoration(
            color: AgentTheme.surface,
            borderRadius: BorderRadius.circular(24),
            border: Border.all(color: AgentTheme.surfaceBorder),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.only(left: 4, bottom: 4, top: 2),
                child: _modelSelector(),
              ),
              Row(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Expanded(
                child: TextField(
                  controller: _input,
                  minLines: 1,
                  maxLines: 5,
                  textInputAction: TextInputAction.newline,
                  style: AgentTypography.fontSans(
                      color: AgentTheme.textPrimary, fontSize: 14.5),
                  decoration: InputDecoration(
                    hintText: 'Ask anything',
                    hintStyle: AgentTypography.fontSans(
                        color: AgentTheme.textMuted, fontSize: 14.5),
                    border: InputBorder.none,
                    contentPadding: const EdgeInsets.symmetric(
                        horizontal: 12, vertical: 10),
                  ),
                ),
              ),
              GestureDetector(
                onTap: _sending ? null : _send,
                child: Container(
                  width: 40,
                  height: 40,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: _sending
                        ? AgentTheme.primary.withValues(alpha: 0.4)
                        : AgentTheme.primary,
                    shape: BoxShape.circle,
                  ),
                  child: Icon(
                    _sending ? Icons.hourglass_empty_rounded : Icons.arrow_upward_rounded,
                    color: Colors.white,
                    size: 20,
                  ),
                ),
              ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// 6. History tab — real chats + coding sessions, merged by recency
// ---------------------------------------------------------------------------
/// One unified History row (either a persisted chat thread or a coding session).
class _HistItem {
  final bool isChat;
  final String id;
  final String title;
  final String subtitle;
  final String status; // code sessions only
  final String timestamp; // ISO, used for sort + display
  _HistItem({
    required this.isChat,
    required this.id,
    required this.title,
    required this.subtitle,
    required this.status,
    required this.timestamp,
  });
}

class HistoryPage extends StatefulWidget {
  final AgentApi api;
  const HistoryPage({super.key, required this.api});
  @override
  State<HistoryPage> createState() => _HistoryPageState();
}

class _HistoryPageState extends State<HistoryPage> {
  late Future<List<_HistItem>> _items;

  @override
  void initState() {
    super.initState();
    _items = _load();
  }

  Future<List<_HistItem>> _load() async {
    final threads = await widget.api.listThreads();
    final sessions = await widget.api.listSessions();
    final items = <_HistItem>[
      for (final t in threads)
        _HistItem(
          isChat: true,
          id: t.id,
          title: t.title,
          subtitle: t.modelProvider.isEmpty
              ? 'Chat'
              : '${t.modelProvider}/${t.modelName}',
          status: '',
          timestamp: t.updatedAt,
        ),
      for (final s in sessions)
        _HistItem(
          isChat: false,
          id: s.id,
          title: s.repoFullName,
          subtitle: 'branch ${s.branch}  ·  ${s.modelProvider}/${s.modelName}',
          status: s.status,
          timestamp: s.createdAt,
        ),
    ];
    // Newest first (ISO timestamps sort lexicographically).
    items.sort((a, b) => b.timestamp.compareTo(a.timestamp));
    return items;
  }

  void _refresh() {
    setState(() {
      _items = _load();
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AgentTheme.bg,
      appBar: AppBar(
        title: Text('History',
            style: AgentTypography.fontSans(
                fontWeight: FontWeight.w600, fontSize: 15)),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            icon: const Icon(Icons.refresh_rounded,
                size: 20, color: AgentTheme.textMuted),
            onPressed: _refresh,
          ),
        ],
      ),
      body: SafeArea(
        child: FutureBuilder<List<_HistItem>>(
          future: _items,
          builder: (context, snap) {
            if (snap.connectionState == ConnectionState.waiting) {
              return const Center(
                child: SizedBox(
                  width: 24,
                  height: 24,
                  child: CircularProgressIndicator(
                    strokeWidth: 2.2,
                    valueColor: AlwaysStoppedAnimation<Color>(
                        AgentTheme.primaryHover),
                  ),
                ),
              );
            }
            if (snap.hasError) {
              return _centeredMessage(
                  'Could not load history:\n${snap.error}', isError: true);
            }
            final items = snap.data ?? [];
            if (items.isEmpty) {
              return _centeredMessage(
                  'Nothing here yet.\nStart a chat or a coding session.');
            }
            return RefreshIndicator(
              onRefresh: () async => _refresh(),
              color: AgentTheme.primaryHover,
              backgroundColor: AgentTheme.surface,
              child: ListView.builder(
                padding:
                    const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                itemCount: items.length,
                itemBuilder: (context, i) => _card(items[i]),
              ),
            );
          },
        ),
      ),
    );
  }

  void _open(_HistItem it) {
    Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => it.isChat
          ? ConversationPage(api: widget.api, initialThreadId: it.id)
          : ChatPage(api: widget.api, sessionId: it.id),
    ));
  }

  Widget _card(_HistItem it) {
    return GestureDetector(
      onTap: () => _open(it),
      child: Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: AgentTheme.surface,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: AgentTheme.surfaceBorder),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(it.isChat ? Icons.forum_rounded : Icons.folder_outlined,
                    size: 16, color: AgentTheme.primaryHover),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    it.title,
                    overflow: TextOverflow.ellipsis,
                    style: AgentTypography.fontMono(
                      color: AgentTheme.textPrimary,
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                _typeBadge(it.isChat),
                if (!it.isChat) ...[
                  const SizedBox(width: 6),
                  _statusBadge(it.status),
                ],
              ],
            ),
            const SizedBox(height: 8),
            Text(
              it.subtitle,
              style: AgentTypography.fontMono(
                  color: AgentTheme.textMuted, fontSize: 11),
            ),
            if (it.timestamp.isNotEmpty) ...[
              const SizedBox(height: 3),
              Text(
                it.timestamp.replaceFirst('T', ' ').split('.').first,
                style: AgentTypography.fontMono(
                    color: AgentTheme.textMuted.withValues(alpha: 0.7),
                    fontSize: 10.5),
              ),
            ],
            const SizedBox(height: 10),
            Align(
              alignment: Alignment.centerLeft,
              child: FilledButton.icon(
                onPressed: () => _open(it),
                style: FilledButton.styleFrom(
                  backgroundColor: AgentTheme.surfaceElevated,
                  foregroundColor: AgentTheme.textPrimary,
                  padding:
                      const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(8)),
                ),
                icon: const Icon(Icons.open_in_new_rounded, size: 15),
                label: Text('Open',
                    style: AgentTypography.fontSans(
                        fontSize: 12.5, fontWeight: FontWeight.w600)),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _typeBadge(bool isChat) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2.5),
      decoration: BoxDecoration(
        color: AgentTheme.primaryGlow,
        borderRadius: BorderRadius.circular(5),
        border: Border.all(color: AgentTheme.primary.withValues(alpha: 0.4)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(isChat ? Icons.forum_rounded : Icons.code_rounded,
              size: 11, color: AgentTheme.primaryHover),
          const SizedBox(width: 3),
          Text(
            isChat ? 'CHAT' : 'CODE',
            style: AgentTypography.fontMono(
              color: AgentTheme.primaryHover,
              fontSize: 9.5,
              fontWeight: FontWeight.bold,
            ),
          ),
        ],
      ),
    );
  }

  Widget _statusBadge(String status) {
    final active = status == 'active';
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2.5),
      decoration: BoxDecoration(
        color: active
            ? AgentTheme.success.withValues(alpha: 0.15)
            : AgentTheme.surfaceElevated,
        borderRadius: BorderRadius.circular(5),
      ),
      child: Text(
        status.toUpperCase(),
        style: AgentTypography.fontMono(
          color: active ? AgentTheme.success : AgentTheme.textMuted,
          fontSize: 9.5,
          fontWeight: FontWeight.bold,
        ),
      ),
    );
  }

  Widget _centeredMessage(String text, {bool isError = false}) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(28),
        child: Text(
          text,
          textAlign: TextAlign.center,
          style: AgentTypography.fontSans(
            color: isError ? AgentTheme.error : AgentTheme.textMuted,
            fontSize: 13,
            height: 1.4,
          ),
        ),
      ),
    );
  }
}
