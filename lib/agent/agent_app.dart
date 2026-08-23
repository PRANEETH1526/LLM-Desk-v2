/// Production-Grade Mobile Agent UI for LLM-Desk.
/// Designed for autonomous AI coding agent workflows (Cursor / Linear / Replit / Vercel v0 style):
/// - Palette: Obsidian #09090E, Elevated Surface #13121B, Soft Glass Border #222030,
///            Vibrant Violet #7C5CFC, Live Mint #00E5A3, Sunset Coral #FF4D6D, Tool Amber #FFB020.
/// - Typography: Bespoke typography hierarchy with system fallbacks (SF Pro / Inter / Roboto / JetBrains Mono / Consolas).
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import 'agent_api.dart';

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
      home: const ConnectPage(),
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
              color: AgentTheme.textMuted.withOpacity(0.5),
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
                color: AgentTheme.primary.withOpacity(0.35),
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
        disabledBackgroundColor: AgentTheme.primary.withOpacity(0.35),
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
// 1. Connect Page (Production Auth & Daemon Connection)
// ---------------------------------------------------------------------------
class ConnectPage extends StatefulWidget {
  const ConnectPage({super.key});
  @override
  State<ConnectPage> createState() => _ConnectPageState();
}

class _ConnectPageState extends State<ConnectPage> {
  final _url = TextEditingController(
    text: defaultTargetPlatform == TargetPlatform.android
        ? 'http://10.0.2.2:8000'
        : 'http://127.0.0.1:8000',
  );
  final _email = TextEditingController(text: 'pilot@example.com');
  final _password = TextEditingController(text: 'password123');
  String? _busy;
  String? _error;

  Future<void> _go({required bool register}) async {
    setState(() {
      _busy = register ? 'Registering user…' : 'Authenticating…';
      _error = null;
    });
    final api = AgentApi(_url.text.trim());
    try {
      if (register) {
        await api.register(_email.text.trim(), _password.text);
      } else {
        await api.login(_email.text.trim(), _password.text);
      }
      if (!mounted) return;
      Navigator.of(context).push(
          MaterialPageRoute(builder: (_) => SetupPage(api: api)));
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AgentTheme.bg,
      body: Container(
        decoration: const BoxDecoration(
          gradient: RadialGradient(
            center: Alignment(0, -0.6),
            radius: 1.2,
            colors: [
              AgentTheme.primaryGlow,
              AgentTheme.bg,
            ],
          ),
        ),
        child: SafeArea(
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 32),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    // Brand Badge Header
                    Center(
                      child: Container(
                        width: 64,
                        height: 64,
                        decoration: BoxDecoration(
                          color: AgentTheme.surfaceElevated,
                          borderRadius: BorderRadius.circular(18),
                          border: Border.all(
                            color: AgentTheme.primary.withOpacity(0.4),
                            width: 1.5,
                          ),
                          boxShadow: [
                            BoxShadow(
                              color: AgentTheme.primary.withOpacity(0.3),
                              blurRadius: 24,
                              spreadRadius: 2,
                            ),
                          ],
                        ),
                        child: const Icon(
                          Icons.terminal_rounded,
                          color: AgentTheme.primaryHover,
                          size: 32,
                        ),
                      ),
                    ),
                    const SizedBox(height: 18),
                    Text(
                      'LLM DESK AGENT',
                      textAlign: TextAlign.center,
                      style: AgentTypography.fontMono(
                        fontSize: 20,
                        fontWeight: FontWeight.w800,
                        letterSpacing: 2.0,
                        color: AgentTheme.textPrimary,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Container(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 8, vertical: 3),
                          decoration: BoxDecoration(
                            color: AgentTheme.primaryGlow,
                            borderRadius: BorderRadius.circular(20),
                            border: Border.all(
                              color: AgentTheme.primary.withOpacity(0.3),
                            ),
                          ),
                          child: Text(
                            'v1.2.0 • BYOK Autonomous Engine',
                            style: AgentTypography.fontSans(
                              fontSize: 11,
                              fontWeight: FontWeight.w500,
                              color: AgentTheme.primaryHover,
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 28),

                    // Main Form Card
                    Container(
                      padding: const EdgeInsets.all(22),
                      decoration: BoxDecoration(
                        color: AgentTheme.surface,
                        borderRadius: BorderRadius.circular(20),
                        border: Border.all(color: AgentTheme.surfaceBorder),
                        boxShadow: const [
                          BoxShadow(
                            color: Colors.black38,
                            blurRadius: 20,
                            offset: Offset(0, 8),
                          ),
                        ],
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Row(
                            children: [
                              const Icon(
                                Icons.cloud_done_outlined,
                                size: 16,
                                color: AgentTheme.success,
                              ),
                              const SizedBox(width: 8),
                              Text(
                                'DAEMON ENDPOINT',
                                style: AgentTypography.fontMono(
                                  fontSize: 11,
                                  fontWeight: FontWeight.w700,
                                  color: AgentTheme.textSecondary,
                                  letterSpacing: 0.8,
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 8),
                          _devField(
                            controller: _url,
                            label: 'Backend Server URL',
                            hint: 'http://127.0.0.1:8000',
                            prefixIcon: Icons.lan_outlined,
                          ),

                          // Quick Preset Host Chips
                          Wrap(
                            spacing: 6,
                            runSpacing: 6,
                            children: [
                              ActionChip(
                                label: Text(
                                  'http://10.0.2.2:8000 (Android)',
                                  style: AgentTypography.fontMono(
                                    fontSize: 10.5,
                                    color: AgentTheme.primaryHover,
                                  ),
                                ),
                                backgroundColor: AgentTheme.primaryGlow,
                                side: BorderSide(
                                  color: AgentTheme.primary.withOpacity(0.4),
                                ),
                                padding: EdgeInsets.zero,
                                onPressed: () {
                                  setState(() => _url.text = 'http://10.0.2.2:8000');
                                },
                              ),
                              ActionChip(
                                label: Text(
                                  'http://127.0.0.1:8000 (Local)',
                                  style: AgentTypography.fontMono(
                                    fontSize: 10.5,
                                    color: AgentTheme.textMuted,
                                  ),
                                ),
                                backgroundColor: AgentTheme.surfaceElevated,
                                side: const BorderSide(
                                  color: AgentTheme.surfaceBorder,
                                ),
                                padding: EdgeInsets.zero,
                                onPressed: () {
                                  setState(() => _url.text = 'http://127.0.0.1:8000');
                                },
                              ),
                            ],
                          ),
                          const SizedBox(height: 12),
                          _devField(
                            controller: _email,
                            label: 'Account Email',
                            hint: 'pilot@example.com',
                            prefixIcon: Icons.alternate_email_rounded,
                          ),
                          _devField(
                            controller: _password,
                            label: 'Security Password',
                            prefixIcon: Icons.lock_outline_rounded,
                            obscure: true,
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
                                    color: AgentTheme.error.withOpacity(0.4)),
                              ),
                              child: Row(
                                children: [
                                  const Icon(Icons.error_outline_rounded,
                                      size: 18, color: AgentTheme.error),
                                  const SizedBox(width: 10),
                                  Expanded(
                                    child: Text(
                                      _error!,
                                      style: AgentTypography.fontSans(
                                        color: AgentTheme.error,
                                        fontSize: 12.5,
                                        height: 1.3,
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            ),

                          if (_busy != null)
                            Padding(
                              padding: const EdgeInsets.symmetric(vertical: 14),
                              child: Row(
                                mainAxisAlignment: MainAxisAlignment.center,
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
                                  Text(
                                    _busy!,
                                    style: AgentTypography.fontMono(
                                      color: AgentTheme.textSecondary,
                                      fontSize: 13,
                                    ),
                                  ),
                                ],
                              ),
                            )
                          else
                            Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                _devButton(
                                  onPressed: () => _go(register: false),
                                  text: 'Log in to Server',
                                  icon: Icons.login_rounded,
                                ),
                                const SizedBox(height: 10),
                                Center(
                                  child: TextButton(
                                    onPressed: () => _go(register: true),
                                    style: TextButton.styleFrom(
                                      foregroundColor: AgentTheme.textMuted,
                                    ),
                                    child: Text(
                                      'Register new agent account',
                                      style: AgentTypography.fontSans(
                                        fontSize: 13,
                                        fontWeight: FontWeight.w500,
                                        color: AgentTheme.textMuted,
                                      ),
                                    ),
                                  ),
                                ),
                              ],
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
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// 2. Setup Page (BYOK Setup & Repository Target)
// ---------------------------------------------------------------------------
class SetupPage extends StatefulWidget {
  final AgentApi api;
  const SetupPage({super.key, required this.api});
  @override
  State<SetupPage> createState() => _SetupPageState();
}

class _SetupPageState extends State<SetupPage> {
  String _provider = 'openai';
  final _llmKey = TextEditingController(text: 'sk-demo-key-1234');
  final _pat = TextEditingController(text: 'ghp_demo_pat_5678');
  final _repo = TextEditingController(text: 'demo/repo');
  final _branch = TextEditingController(text: 'main');
  final _model = TextEditingController(text: 'gpt-4o-mini');
  String? _busy;
  String? _error;

  Future<void> _create() async {
    setState(() {
      _busy = 'Provisioning sandbox & cloning repo…';
      _error = null;
    });
    try {
      await widget.api.addCredential(
          kind: 'llm_provider', providerName: _provider, secret: _llmKey.text);
      await widget.api.addCredential(
          kind: 'git_host', providerName: 'github', secret: _pat.text);
      final sid = await widget.api.createSession(
        repoFullName: _repo.text.trim(),
        branch: _branch.text.trim(),
        modelProvider: _provider,
        modelName: _model.text.trim(),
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
    return Scaffold(
      backgroundColor: AgentTheme.bg,
      appBar: AppBar(
        title: Text(
          'Keys & Sandbox Setup',
          style: AgentTypography.fontSans(fontWeight: FontWeight.w600, fontSize: 15),
        ),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 10, vertical: 4),
                        decoration: BoxDecoration(
                          color: AgentTheme.primaryGlow,
                          borderRadius: BorderRadius.circular(6),
                          border: Border.all(
                              color: AgentTheme.primary.withOpacity(0.4)),
                        ),
                        child: Text(
                          'BYOK PARADIGM',
                          style: AgentTypography.fontMono(
                            fontSize: 10.5,
                            fontWeight: FontWeight.w800,
                            color: AgentTheme.primaryHover,
                            letterSpacing: 0.8,
                          ),
                        ),
                      ),
                      const Spacer(),
                      Text(
                        'Step 2 of 2',
                        style: AgentTypography.fontSans(
                          fontSize: 12,
                          color: AgentTheme.textMuted,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  Text(
                    'Target Repository & Credentials',
                    style: AgentTypography.fontSans(
                      fontSize: 21,
                      fontWeight: FontWeight.bold,
                      color: AgentTheme.textPrimary,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    'Your API keys and GitHub PAT are sent directly to your isolated sandbox.',
                    style: AgentTypography.fontSans(
                      fontSize: 13,
                      color: AgentTheme.textMuted,
                      height: 1.35,
                    ),
                  ),
                  const SizedBox(height: 20),

                  // Provider Selection Cards
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'MODEL PROVIDER',
                        style: AgentTypography.fontSans(
                          color: AgentTheme.textMuted,
                          fontSize: 11,
                          fontWeight: FontWeight.w700,
                          letterSpacing: 0.8,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Row(
                        children: [
                          Expanded(
                            child: _providerCard(
                              id: 'openai',
                              title: 'OpenAI',
                              icon: Icons.auto_awesome_rounded,
                            ),
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: _providerCard(
                              id: 'anthropic',
                              title: 'Anthropic',
                              icon: Icons.psychology_rounded,
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                  const SizedBox(height: 14),

                  // Credentials & Repository Card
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
                        _devField(
                          controller: _llmKey,
                          label: 'Provider API Key (BYOK)',
                          hint: 'sk-...',
                          prefixIcon: Icons.key_rounded,
                          obscure: true,
                        ),
                        _devField(
                          controller: _pat,
                          label: 'GitHub PAT (BYOK)',
                          hint: 'ghp_...',
                          prefixIcon: Icons.token_rounded,
                          obscure: true,
                        ),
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
                        _devField(
                          controller: _model,
                          label: 'Model Name',
                          hint: 'gpt-4o-mini',
                          prefixIcon: Icons.memory_rounded,
                        ),

                        // Quick Model Suggestion Pills
                        const SizedBox(height: 4),
                        Wrap(
                          spacing: 6,
                          children: [
                            for (final m in ['gpt-4o-mini', 'gpt-4o', 'claude-3-5-sonnet'])
                              InkWell(
                                onTap: () => setState(() => _model.text = m),
                                borderRadius: BorderRadius.circular(14),
                                child: Container(
                                  padding: const EdgeInsets.symmetric(
                                      horizontal: 8, vertical: 3),
                                  decoration: BoxDecoration(
                                    color: _model.text == m
                                        ? AgentTheme.primaryGlow
                                        : AgentTheme.surfaceElevated,
                                    borderRadius: BorderRadius.circular(14),
                                    border: Border.all(
                                      color: _model.text == m
                                          ? AgentTheme.primary.withOpacity(0.5)
                                          : AgentTheme.surfaceBorder,
                                    ),
                                  ),
                                  child: Text(
                                    m,
                                    style: AgentTypography.fontMono(
                                      fontSize: 10.5,
                                      color: _model.text == m
                                          ? AgentTheme.primaryHover
                                          : AgentTheme.textMuted,
                                    ),
                                  ),
                                ),
                              ),
                          ],
                        ),
                        const SizedBox(height: 16),

                        if (_error != null)
                          Container(
                            margin: const EdgeInsets.only(bottom: 14),
                            padding: const EdgeInsets.all(12),
                            decoration: BoxDecoration(
                              color: AgentTheme.errorBg,
                              borderRadius: BorderRadius.circular(10),
                              border: Border.all(
                                  color: AgentTheme.error.withOpacity(0.4)),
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
                            onPressed: _create,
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

  Widget _providerCard({
    required String id,
    required String title,
    required IconData icon,
  }) {
    final selected = _provider == id;
    return GestureDetector(
      onTap: () => setState(() => _provider = id),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        decoration: BoxDecoration(
          color: selected ? AgentTheme.surfaceHover : AgentTheme.surfaceElevated,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(
            color: selected ? AgentTheme.primary : AgentTheme.surfaceBorder,
            width: selected ? 1.8 : 1,
          ),
        ),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(
              icon,
              size: 18,
              color: selected ? AgentTheme.primaryHover : AgentTheme.textMuted,
            ),
            const SizedBox(width: 8),
            Text(
              title,
              style: AgentTypography.fontSans(
                fontSize: 13.5,
                fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
                color: selected
                    ? AgentTheme.textPrimary
                    : AgentTheme.textMuted,
              ),
            ),
          ],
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

class _ChatPageState extends State<ChatPage> {
  final _input =
      TextEditingController(text: 'Add a subtract function to app.py');
  final _scroll = ScrollController();
  final List<TimelineItem> _items = [];
  List<DiffEntry> _diffs = [];
  bool _running = false;

  void _add(TimelineItem it) {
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

  Future<void> _send() async {
    final text = _input.text.trim();
    if (text.isEmpty || _running) return;
    _input.clear();
    setState(() {
      _running = true;
      _diffs = [];
    });
    _add(TimelineItem('user', text));

    try {
      await widget.api.postMessage(widget.sessionId, text);
      TimelineItem? assistant;
      await for (final ev in widget.api.streamEvents(widget.sessionId)) {
        switch (ev.event) {
          case 'message.start':
            _add(TimelineItem('status', '● agent session loop started'));
          case 'token':
            final chunk = ev.data['text'] as String? ?? '';
            if (assistant == null) {
              assistant = TimelineItem('assistant', chunk);
              _add(assistant);
            } else {
              setState(() => assistant!.text += chunk);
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
            break;
          case 'error':
            _add(TimelineItem('error', '⚠ ${ev.data['message']}', ok: false));
          case 'done':
            break;
        }
      }
      await _loadDiffs();
    } catch (e) {
      _add(TimelineItem('error', '⚠ $e', ok: false));
    } finally {
      if (mounted) setState(() => _running = false);
    }
  }

  Future<void> _loadDiffs() async {
    final diffs = await widget.api.pendingDiffs(widget.sessionId);
    setState(() => _diffs = diffs);
    _scrollDown();
  }

  Future<void> _approve() async {
    try {
      final res = await widget.api
          .approve(widget.sessionId, 'Approved via mobile client');
      _add(TimelineItem(
          'status',
          '✓ committed ${res['commit_sha']?.toString().substring(0, 7)} · pushed=${res['pushed']} · ${(res['files'] as List).join(', ')}'));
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
                color: AgentTheme.textMuted.withOpacity(0.7),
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
              child: Row(
                children: [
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
                          color: AgentTheme.textMuted.withOpacity(0.6),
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
                          AgentTheme.primary.withOpacity(0.4),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(10),
                      ),
                    ),
                    icon: const Icon(Icons.send, size: 18),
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
                                    ? AgentTheme.success.withOpacity(0.15)
                                    : AgentTheme.error.withOpacity(0.15),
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
        child: Text(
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
          border: Border.all(color: AgentTheme.error.withOpacity(0.4)),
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
        border: Border.all(color: AgentTheme.actionAmber.withOpacity(0.6)),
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
